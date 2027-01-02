use montymi_cryptokit::{key_id, transcript, verify_hybrid, HybridProof, TrustedKeys, PROFILE};
use montymi_cryptokit::wire::{decode_envelope, encode_envelope, verify_envelope};
use std::{fs, path::PathBuf};

#[test]
fn python_generated_signatures_verify_and_fail_closed() {
    let dir = PathBuf::from(std::env::var_os("CRYPTOKIT_VECTOR_DIR")
        .expect("run Python emit_vector.py first; interoperability is mandatory"));
    let read = |name: &str| fs::read(dir.join(name)).unwrap();
    let ed = read("ed.pub");
    let pq = read("pq.pub");
    let ed_sig = read("ed.sig");
    let pq_sig = read("pq.sig");
    let payload = read("payload");
    let id = String::from_utf8(read("key-id")).unwrap();
    let purpose = String::from_utf8(read("purpose")).unwrap();
    let epoch = String::from_utf8(read("epoch")).unwrap().parse::<u64>().unwrap();
    let keys = TrustedKeys { ed25519: &ed, mldsa65: &pq, epoch };
    let proof = HybridProof {
        profile: PROFILE, key_id: &id, epoch, ed25519: &ed_sig, mldsa65: &pq_sig,
    };
    let purpose = purpose.as_str();
    assert_eq!(key_id(&keys).unwrap(), id);
    assert_eq!(transcript(&keys, purpose, &payload).unwrap(), read("transcript"));
    assert!(verify_hybrid(&keys, purpose, &payload, &proof).is_ok());
    let envelope = read("envelope.json");
    let decoded = decode_envelope(&envelope).unwrap();
    assert_eq!(decoded.payload, payload);
    assert_eq!(decoded.proof.epoch, epoch);
    assert_eq!(decoded.proof.ed25519, ed_sig);
    assert_eq!(decoded.proof.mldsa65, pq_sig);
    assert_eq!(encode_envelope(&payload, &proof).unwrap(), envelope);
    assert_eq!(verify_envelope(&keys, purpose, &envelope).unwrap(), payload);
    assert!(verify_envelope(&keys, "hades.release.v1", &envelope).is_err());
    assert!(verify_hybrid(&keys, "hades.release.v1", &payload, &proof).is_err());
    assert!(verify_hybrid(&keys, purpose, b"altered", &proof).is_err());
    for bad in [
        HybridProof { profile: "ed25519", ..proof },
        HybridProof { key_id: "wrong", ..proof },
        HybridProof { epoch: 8, ..proof },
        HybridProof { ed25519: &[], ..proof },
        HybridProof { mldsa65: &[], ..proof },
    ] {
        assert!(verify_hybrid(&keys, purpose, &payload, &bad).is_err());
    }
    let mut bad_ed = ed_sig.clone();
    bad_ed[0] ^= 1;
    let mut bad_pq = pq_sig.clone();
    bad_pq[0] ^= 1;
    for bad in [
        HybridProof { ed25519: &bad_ed, ..proof },
        HybridProof { mldsa65: &bad_pq, ..proof },
    ] {
        assert!(verify_hybrid(&keys, purpose, &payload, &bad).is_err());
    }
    let changed = TrustedKeys { epoch: 8, ..keys };
    assert!(verify_hybrid(&changed, purpose, &payload, &proof).is_err());
    assert!(verify_envelope(&changed, purpose, &envelope).is_err());
}
