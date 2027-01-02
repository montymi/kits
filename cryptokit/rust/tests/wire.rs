//! Transport conformance: serialization never establishes trust or policy.

use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use montymi_cryptokit::{
    wire::{decode_envelope, encode_envelope, verify_envelope, OwnedHybridProof, MAX_ENVELOPE_BYTES},
    TrustedKeys, MAX_PAYLOAD, PROFILE,
};
use serde_json::{json, Value};

fn public_key_hex(encoded: &str, expected_bytes: usize) -> Vec<u8> {
    let hex = encoded.trim();
    assert_eq!(hex.len(), expected_bytes * 2);
    (0..hex.len())
        .step_by(2)
        .map(|index| u8::from_str_radix(&hex[index..index + 2], 16).unwrap())
        .collect()
}

#[test]
fn committed_rust_proof_preserves_the_existing_admission_payload() {
    let ed = public_key_hex(
        include_str!("../../tests/fixtures/hybrid-admission/ed25519.hex"),
        32,
    );
    let pq = public_key_hex(
        include_str!("../../tests/fixtures/hybrid-admission/mldsa65.hex"),
        1952,
    );
    // These public fixture keys and caller constants are independent of the
    // incoming envelope. They confer no live identity or admission authority.
    let keys = TrustedKeys { ed25519: &ed, mldsa65: &pq, epoch: 7 };
    let expected: Value = serde_json::from_str(include_str!(
        "../../examples/fixtures/symphony-admission.json"
    )).unwrap();
    let payload = URL_SAFE_NO_PAD
        .decode(expected["payload_base64url"].as_str().unwrap())
        .unwrap();
    let raw = include_bytes!("../../tests/fixtures/hybrid-admission/envelope.json");
    assert_eq!(verify_envelope(&keys, "symphony.admission.v1", raw).unwrap(), payload);
    let decoded = decode_envelope(raw).unwrap();
    assert_eq!(decoded.payload, payload);
    assert_eq!(encode_envelope(&decoded.payload, &decoded.proof.as_proof()).unwrap(), raw.as_slice());
}

fn proof() -> OwnedHybridProof {
    OwnedHybridProof {
        profile: PROFILE.to_owned(),
        key_id: "a".repeat(96),
        epoch: 7,
        // Deliberately unsigned shape fixtures: decoding confers no trust.
        ed25519: vec![0xab; 64],
        mldsa65: vec![0xcd; 3309],
    }
}

fn sample() -> Vec<u8> {
    encode_envelope(b"\0\xff{} \n", &proof().as_proof()).unwrap()
}

fn replace(field: &str, value: Value) -> Vec<u8> {
    let mut object: Value = serde_json::from_slice(&sample()).unwrap();
    object[field] = value;
    serde_json::to_vec(&object).unwrap()
}

#[test]
fn canonical_round_trip_keeps_opaque_payload_and_fixed_signature_order() {
    let raw = sample();
    let decoded = decode_envelope(&raw).unwrap();
    assert_eq!(decoded.payload, b"\0\xff{} \n");
    assert_eq!(decoded.proof, proof());
    assert_eq!(encode_envelope(&decoded.payload, &decoded.proof.as_proof()).unwrap(), raw);

    let fields: Value = serde_json::from_slice(&raw).unwrap();
    let signature = URL_SAFE_NO_PAD.decode(fields["sig"].as_str().unwrap()).unwrap();
    assert_eq!(&signature[..64], &[0xab; 64]);
    assert_eq!(&signature[64..], &[0xcd; 3309]);
    let expected = format!(
        "{{\"alg\":\"{PROFILE}\",\"epoch\":\"7\",\"kid\":\"{}\",\"payload\":\"{}\",\"sig\":\"{}\"}}",
        "a".repeat(96), URL_SAFE_NO_PAD.encode(&decoded.payload), URL_SAFE_NO_PAD.encode(signature),
    );
    assert_eq!(raw, expected.as_bytes());
}

#[test]
fn accepts_json_whitespace_and_field_order_within_the_bound() {
    let fields: Value = serde_json::from_slice(&sample()).unwrap();
    let reordered = format!(
        " \n{{\n\"sig\":{},\"payload\":{},\"kid\":{},\"epoch\":{},\"alg\":{}\n}}\t",
        fields["sig"], fields["payload"], fields["kid"], fields["epoch"], fields["alg"],
    );
    assert_eq!(decode_envelope(reordered.as_bytes()).unwrap(), decode_envelope(&sample()).unwrap());
}

#[test]
fn full_payload_and_u64_epoch_fit_exactly_the_documented_budget() {
    assert_eq!(MAX_ENVELOPE_BYTES, 1_402_804);
    let mut p = proof();
    p.epoch = u64::MAX;
    let payload = vec![0xff; MAX_PAYLOAD];
    let raw = encode_envelope(&payload, &p.as_proof()).unwrap();
    assert_eq!(raw.len(), MAX_ENVELOPE_BYTES);
    let decoded = decode_envelope(&raw).unwrap();
    assert_eq!(decoded.payload, payload);
    assert_eq!(decoded.proof.epoch, u64::MAX);
    let mut oversized = raw;
    oversized.push(b' ');
    assert!(decode_envelope(&oversized).is_err());
    assert!(encode_envelope(&vec![0; MAX_PAYLOAD + 1], &p.as_proof()).is_err());
    assert!(decode_envelope(&replace("payload", json!(URL_SAFE_NO_PAD.encode(vec![0; MAX_PAYLOAD + 1])))).is_err());
}

#[test]
fn refuses_unknown_missing_duplicate_and_nonstring_fields() {
    assert!(decode_envelope(&replace("unknown", json!("value"))).is_err());
    for name in ["alg", "epoch", "kid", "payload", "sig"] {
        let mut object: Value = serde_json::from_slice(&sample()).unwrap();
        object.as_object_mut().unwrap().remove(name);
        assert!(decode_envelope(&serde_json::to_vec(&object).unwrap()).is_err(), "missing {name}");
        for value in [Value::Null, json!(7), json!(true), json!([]), json!({})] {
            assert!(decode_envelope(&replace(name, value)).is_err(), "nonstring {name}");
        }
    }
    let raw = String::from_utf8(sample()).unwrap();
    for name in ["alg", "al\\u0067"] {
        let duplicate = format!("{{\"{name}\":\"{PROFILE}\",{}", &raw[1..]);
        assert!(decode_envelope(duplicate.as_bytes()).is_err());
    }
}

#[test]
fn accepts_only_an_object_and_one_strict_utf8_json_document() {
    let fields: Value = serde_json::from_slice(&sample()).unwrap();
    let positional = json!([fields["alg"], fields["epoch"], fields["kid"], fields["payload"], fields["sig"]]);
    assert!(decode_envelope(&serde_json::to_vec(&positional).unwrap()).is_err());
    for raw in [b"".as_slice(), b"null", b"[]", b"{} {}", b"\xff", b"{\"alg\":\"\\ud800\"}"] {
        assert!(decode_envelope(raw).is_err());
    }
    let mut trailing = sample();
    trailing.extend_from_slice(b" null");
    assert!(decode_envelope(&trailing).is_err());
    let mut bom = vec![0xef, 0xbb, 0xbf];
    bom.extend_from_slice(&sample());
    assert!(decode_envelope(&bom).is_err());
    let mut truncated = sample();
    truncated.pop();
    assert!(decode_envelope(&truncated).is_err());
}

#[test]
fn epoch_is_a_canonical_positive_u64_decimal_string() {
    for text in ["", "0", "00", "01", "+1", "-1", "1.0", "1e1", " 1", "1 ", "١", "18446744073709551616"] {
        assert!(decode_envelope(&replace("epoch", json!(text))).is_err(), "accepted {text:?}");
    }
    for epoch in [1, 7, u64::MAX] {
        let decoded = decode_envelope(&replace("epoch", json!(epoch.to_string()))).unwrap();
        assert_eq!(decoded.proof.epoch, epoch);
    }
}

#[test]
fn profile_and_key_id_are_fixed_and_canonical() {
    for profile in ["", "Ed25519", "unknown", "montymi-ed25519-mldsa65-prototype-v2"] {
        assert!(decode_envelope(&replace("alg", json!(profile))).is_err());
    }
    for key_id in [String::new(), "a".repeat(95), "a".repeat(97), "A".repeat(96), "g".repeat(96), "é".repeat(48)] {
        assert!(decode_envelope(&replace("kid", json!(key_id))).is_err());
    }
}

#[test]
fn base64_is_url_safe_unpadded_and_canonical_with_exact_signature_length() {
    for text in ["", "A", "_w=", "_w==", "/w", "+w", "_w\n", "_x"] {
        assert!(decode_envelope(&replace("payload", json!(text))).is_err(), "accepted {text:?}");
    }
    assert_eq!(decode_envelope(&replace("payload", json!("_w"))).unwrap().payload, [0xff]);
    for size in [0, 64, 3309, 3372, 3374] {
        assert!(decode_envelope(&replace("sig", json!(URL_SAFE_NO_PAD.encode(vec![0; size])))).is_err());
    }
    let sig = URL_SAFE_NO_PAD.encode(vec![0; 3373]);
    assert!(decode_envelope(&replace("sig", json!(format!("{sig}=")))).is_err());
    let mut noncanonical = sig;
    noncanonical.pop();
    noncanonical.push('B');
    assert!(decode_envelope(&replace("sig", json!(noncanonical))).is_err());
}

#[test]
fn encoder_refuses_shape_errors_without_claiming_verification() {
    let good = proof();
    assert!(encode_envelope(b"", &good.as_proof()).is_err());
    for bad in [
        OwnedHybridProof { profile: "Ed25519".to_owned(), ..proof() },
        OwnedHybridProof { key_id: "a".repeat(95), ..proof() },
        OwnedHybridProof { epoch: 0, ..proof() },
        OwnedHybridProof { ed25519: vec![0; 63], ..proof() },
        OwnedHybridProof { mldsa65: vec![0; 3308], ..proof() },
    ] {
        assert!(encode_envelope(b"opaque", &bad.as_proof()).is_err());
    }
}
