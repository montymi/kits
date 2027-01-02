//! Experimental verify-only hybrid proof foundation. Never selects policy from a proof.

pub mod wire;

use aws_lc_rs::{
    digest::{digest, SHA384},
    signature::{UnparsedPublicKey, ED25519, ML_DSA_65},
};

pub const PROFILE: &str = "montymi-ed25519-mldsa65-prototype-v1";
pub const MAX_PAYLOAD: usize = 1024 * 1024;
const KEY_DOMAIN: &[u8] = b"montymi.cryptokit.keypair.v1\0";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct VerificationError;

pub struct TrustedKeys<'a> {
    pub ed25519: &'a [u8],
    pub mldsa65: &'a [u8],
    pub epoch: u64,
}

#[derive(Clone, Copy)]
pub struct HybridProof<'a> {
    pub profile: &'a str,
    pub key_id: &'a str,
    pub epoch: u64,
    pub ed25519: &'a [u8],
    pub mldsa65: &'a [u8],
}

fn fingerprint(keys: &TrustedKeys<'_>) -> Result<[u8; 48], VerificationError> {
    if keys.ed25519.len() != 32 || keys.mldsa65.len() != 1952 || keys.epoch == 0 {
        return Err(VerificationError);
    }
    let mut bytes = KEY_DOMAIN.to_vec();
    bytes.extend_from_slice(keys.ed25519);
    bytes.extend_from_slice(keys.mldsa65);
    digest(&SHA384, &bytes).as_ref().try_into().map_err(|_| VerificationError)
}

pub fn key_id(keys: &TrustedKeys<'_>) -> Result<String, VerificationError> {
    use std::fmt::Write;
    let mut id = String::with_capacity(96);
    for byte in fingerprint(keys)? {
        write!(&mut id, "{byte:02x}").map_err(|_| VerificationError)?;
    }
    Ok(id)
}

pub fn transcript(
    keys: &TrustedKeys<'_>, purpose: &str, payload: &[u8],
) -> Result<Vec<u8>, VerificationError> {
    let p = purpose.as_bytes();
    if p.is_empty() || p.len() > 64 || !p[0].is_ascii_lowercase()
        || !p.iter().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit()
                         || *b == b'.' || *b == b'-')
        || payload.is_empty() || payload.len() > MAX_PAYLOAD
    {
        return Err(VerificationError);
    }
    let domain = format!("montymi.cryptokit/{PROFILE}/{purpose}");
    let mut message = format!("DSSEv1 {} {} {} ", domain.len(), domain, 56 + payload.len())
        .into_bytes();
    message.extend_from_slice(&fingerprint(keys)?);
    message.extend_from_slice(&keys.epoch.to_be_bytes());
    message.extend_from_slice(payload);
    Ok(message)
}

/// The registry, purpose and payload are supplied by the trusted caller.
/// Both raw signatures must verify. No fallback, negotiation, or enrollment.
pub fn verify_hybrid(
    keys: &TrustedKeys<'_>, purpose: &str, payload: &[u8], proof: &HybridProof<'_>,
) -> Result<(), VerificationError> {
    let message = transcript(keys, purpose, payload)?;
    if proof.profile != PROFILE || proof.key_id != key_id(keys)?.as_str()
        || proof.epoch != keys.epoch || proof.ed25519.len() != 64
        || proof.mldsa65.len() != 3309
    {
        return Err(VerificationError);
    }
    UnparsedPublicKey::new(&ED25519, keys.ed25519)
        .verify(&message, proof.ed25519).map_err(|_| VerificationError)?;
    UnparsedPublicKey::new(&ML_DSA_65, keys.mldsa65)
        .verify(&message, proof.mldsa65).map_err(|_| VerificationError)?;
    Ok(())
}
