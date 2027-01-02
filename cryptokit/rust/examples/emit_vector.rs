//! Emit a disposable public fixture for Rust-to-Python conformance.
//!
//! Signing is confined to this example. It exports no private key material and
//! performs no enrollment, authorization, claim or execution.

use aws_lc_rs::signature::{Ed25519KeyPair, KeyPair, PqdsaKeyPair, ML_DSA_65_SIGNING};
use montymi_cryptokit::{key_id, transcript, HybridProof, TrustedKeys, PROFILE};
use montymi_cryptokit::wire::{encode_envelope, verify_envelope};
use std::{env, error::Error, fs, io, io::Write, path::PathBuf};

fn run() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    if args.len() != 1 && args.len() != 3 {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "usage: emit_vector NEW_OUTPUT_DIR [PAYLOAD_FILE PURPOSE]",
        )
        .into());
    }
    let out = PathBuf::from(&args[0]);
    let (payload, purpose) = if args.len() == 3 {
        let purpose = args[2].to_str().ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidInput, "purpose must be UTF-8")
        })?;
        (fs::read(&args[1])?, purpose)
    } else {
        (
            br#"{"operation":"test","nonce":"fixture"}"#.to_vec(),
            "hades.approval.v1",
        )
    };

    let ed = Ed25519KeyPair::generate()
        .map_err(|_| io::Error::other("disposable Ed25519 key generation failed"))?;
    let pq = PqdsaKeyPair::generate(&ML_DSA_65_SIGNING)
        .map_err(|_| io::Error::other("disposable ML-DSA-65 key generation failed"))?;
    let keys = TrustedKeys {
        ed25519: ed.public_key().as_ref(),
        mldsa65: pq.public_key().as_ref(),
        epoch: 7,
    };
    let message = transcript(&keys, purpose, &payload)
        .map_err(|_| io::Error::other("fixture inputs do not match the prototype profile"))?;
    let id = key_id(&keys).map_err(|_| io::Error::other("fixture key binding failed"))?;
    let ed_signature = ed.sign(&message);
    let mut pq_signature = vec![0; pq.algorithm().signature_len()];
    let used = pq
        .sign(&message, &mut pq_signature)
        .map_err(|_| io::Error::other("fixture ML-DSA-65 signing failed"))?;
    pq_signature.truncate(used);
    let epoch = keys.epoch.to_string();
    let proof = HybridProof {
        profile: PROFILE,
        key_id: &id,
        epoch: keys.epoch,
        ed25519: ed_signature.as_ref(),
        mldsa65: &pq_signature,
    };
    let envelope = encode_envelope(&payload, &proof)
        .map_err(|_| io::Error::other("fixture envelope encoding failed"))?;
    let verified_payload = verify_envelope(&keys, purpose, &envelope)
        .map_err(|_| io::Error::other("fixture envelope verification failed"))?;
    if verified_payload != payload {
        return Err(io::Error::other("fixture envelope changed payload bytes").into());
    }

    // A new directory prevents a stale file or a private key from becoming part
    // of the exported fixture. Every exported value below is public test data.
    fs::create_dir(&out)?;
    for (name, value) in [
        ("ed.pub", keys.ed25519),
        ("pq.pub", keys.mldsa65),
        ("ed.sig", ed_signature.as_ref()),
        ("pq.sig", pq_signature.as_slice()),
        ("payload", payload.as_slice()),
        ("transcript", message.as_slice()),
        ("key-id", id.as_bytes()),
        ("purpose", purpose.as_bytes()),
        ("epoch", epoch.as_bytes()),
        ("envelope.json", envelope.as_slice()),
    ] {
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(out.join(name))?;
        file.write_all(value)?;
    }
    println!("exported ten public fixture files; disposable private keys were not exported");
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("fixture generation failed: {error}");
        std::process::exit(1);
    }
}
