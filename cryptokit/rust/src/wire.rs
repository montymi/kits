//! Bounded transport for the existing prototype profile.
//!
//! Decoding establishes only the envelope's shape. The caller supplies trusted
//! keys and purpose to verification, then applies its existing payload schema,
//! authorization, lifetime and replay checks to the returned exact bytes.

use crate::{verify_hybrid, HybridProof, TrustedKeys, VerificationError, MAX_PAYLOAD, PROFILE};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use serde::{de::{self, value::MapAccessDeserializer, MapAccess, Visitor}, Deserialize, Serialize};
use std::fmt;

const ED25519_SIGNATURE_BYTES: usize = 64;
const MLDSA65_SIGNATURE_BYTES: usize = 3309;
const SIGNATURE_BYTES: usize = ED25519_SIGNATURE_BYTES + MLDSA65_SIGNATURE_BYTES;
const KEY_ID_BYTES: usize = 96;
const MAX_EPOCH_DECIMAL_BYTES: usize = 20;
// Compact JSON punctuation and the five field names, with empty string values.
const JSON_FRAMING_BYTES: usize = 52;

const fn encoded_len(bytes: usize) -> usize {
    (4 * bytes + 2) / 3
}

/// Largest compact valid envelope: 1 MiB payload, fixed signatures and u64 epoch.
/// Ordinary JSON whitespace and key order are accepted within this same budget.
pub const MAX_ENVELOPE_BYTES: usize = JSON_FRAMING_BYTES
    + PROFILE.len()
    + MAX_EPOCH_DECIMAL_BYTES
    + KEY_ID_BYTES
    + encoded_len(MAX_PAYLOAD)
    + encoded_len(SIGNATURE_BYTES);

/// Owned proof data. A decoded value is untrusted until verification succeeds.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OwnedHybridProof {
    pub profile: String,
    pub key_id: String,
    pub epoch: u64,
    pub ed25519: Vec<u8>,
    pub mldsa65: Vec<u8>,
}

impl OwnedHybridProof {
    pub fn as_proof(&self) -> HybridProof<'_> {
        HybridProof {
            profile: &self.profile,
            key_id: &self.key_id,
            epoch: self.epoch,
            ed25519: &self.ed25519,
            mldsa65: &self.mldsa65,
        }
    }
}

/// An envelope decoded without interpreting or authorizing its payload.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DecodedEnvelope {
    pub payload: Vec<u8>,
    pub proof: OwnedHybridProof,
}

// Declared in canonical field order. Typed serde deserialization refuses
// duplicate names (including escaped aliases), unknown names and nonstrings.
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Fields {
    alg: String,
    epoch: String,
    kid: String,
    payload: String,
    sig: String,
}

// Serde's normal struct visitor also accepts positional arrays. Restrict the
// outer shape to a map while retaining serde's typed field/duplicate handling.
struct ObjectOnly;

impl<'de> Visitor<'de> for ObjectOnly {
    type Value = Fields;

    fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("a hybrid proof envelope object")
    }

    fn visit_map<M: MapAccess<'de>>(self, map: M) -> Result<Fields, M::Error> {
        Fields::deserialize(MapAccessDeserializer::new(map))
    }
}

fn valid_key_id(key_id: &str) -> bool {
    key_id.len() == KEY_ID_BYTES
        && key_id.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

fn decode_epoch(text: &str) -> Result<u64, VerificationError> {
    if text.is_empty()
        || text.len() > MAX_EPOCH_DECIMAL_BYTES
        || text.starts_with('0')
        || !text.bytes().all(|byte| byte.is_ascii_digit())
    {
        return Err(VerificationError);
    }
    text.parse().map_err(|_| VerificationError)
}

fn decode_base64(text: &str, max_bytes: usize) -> Result<Vec<u8>, VerificationError> {
    if text.len() > encoded_len(max_bytes) {
        return Err(VerificationError);
    }
    let decoded = URL_SAFE_NO_PAD.decode(text).map_err(|_| VerificationError)?;
    if decoded.len() > max_bytes || URL_SAFE_NO_PAD.encode(&decoded) != text {
        return Err(VerificationError);
    }
    Ok(decoded)
}

/// Encode shape-checked proof data. Encoding does not verify or authorize it.
/// `sig` is fixed Ed25519 (64 bytes) followed by ML-DSA-65 (3309 bytes).
pub fn encode_envelope(
    payload: &[u8], proof: &HybridProof<'_>,
) -> Result<Vec<u8>, VerificationError> {
    if payload.is_empty() || payload.len() > MAX_PAYLOAD
        || proof.profile != PROFILE || proof.epoch == 0 || !valid_key_id(proof.key_id)
        || proof.ed25519.len() != ED25519_SIGNATURE_BYTES
        || proof.mldsa65.len() != MLDSA65_SIGNATURE_BYTES
    {
        return Err(VerificationError);
    }
    let mut signature = Vec::with_capacity(SIGNATURE_BYTES);
    signature.extend_from_slice(proof.ed25519);
    signature.extend_from_slice(proof.mldsa65);
    let fields = Fields {
        alg: PROFILE.to_owned(),
        epoch: proof.epoch.to_string(),
        kid: proof.key_id.to_owned(),
        payload: URL_SAFE_NO_PAD.encode(payload),
        sig: URL_SAFE_NO_PAD.encode(signature),
    };
    let encoded = serde_json::to_vec(&fields).map_err(|_| VerificationError)?;
    if encoded.len() > MAX_ENVELOPE_BYTES {
        return Err(VerificationError);
    }
    Ok(encoded)
}

/// Decode exactly five string fields, preserving the opaque payload bytes.
/// This function performs no signature verification or trust lookup.
pub fn decode_envelope(raw: &[u8]) -> Result<DecodedEnvelope, VerificationError> {
    if raw.len() > MAX_ENVELOPE_BYTES {
        return Err(VerificationError);
    }
    let mut decoder = serde_json::Deserializer::from_slice(raw);
    let fields = de::Deserializer::deserialize_map(&mut decoder, ObjectOnly)
        .map_err(|_| VerificationError)?;
    decoder.end().map_err(|_| VerificationError)?;
    if fields.alg != PROFILE || !valid_key_id(&fields.kid) {
        return Err(VerificationError);
    }
    let epoch = decode_epoch(&fields.epoch)?;
    let payload = decode_base64(&fields.payload, MAX_PAYLOAD)?;
    let signature = decode_base64(&fields.sig, SIGNATURE_BYTES)?;
    if payload.is_empty() || signature.len() != SIGNATURE_BYTES {
        return Err(VerificationError);
    }
    let (ed25519, mldsa65) = signature.split_at(ED25519_SIGNATURE_BYTES);
    Ok(DecodedEnvelope {
        payload,
        proof: OwnedHybridProof {
            profile: fields.alg,
            key_id: fields.kid,
            epoch,
            ed25519: ed25519.to_vec(),
            mldsa65: mldsa65.to_vec(),
        },
    })
}

/// Verify against caller-supplied keys and purpose, then return exact payload
/// bytes for the caller's existing schema, authorization and replay pipeline.
pub fn verify_envelope(
    keys: &TrustedKeys<'_>, purpose: &str, raw: &[u8],
) -> Result<Vec<u8>, VerificationError> {
    let decoded = decode_envelope(raw)?;
    verify_hybrid(keys, purpose, &decoded.payload, &decoded.proof.as_proof())?;
    Ok(decoded.payload)
}
