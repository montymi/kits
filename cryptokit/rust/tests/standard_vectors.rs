//! Positive published primitive vectors shared with the Python conformance tests.
//! Exact sources, case IDs, byte digests and notices are next to the hex fixtures.

use aws_lc_rs::signature::{UnparsedPublicKey, ED25519, ML_DSA_65};

fn hex_fixture(encoded: &str, expected_bytes: usize) -> Vec<u8> {
    let hex: String = encoded.chars().filter(|c| !c.is_ascii_whitespace()).collect();
    assert_eq!(hex.len(), expected_bytes * 2, "fixture length changed");
    (0..hex.len())
        .step_by(2)
        .map(|index| u8::from_str_radix(&hex[index..index + 2], 16).unwrap())
        .collect()
}

#[test]
fn rfc8032_ed25519_test2() {
    let key = hex_fixture(
        include_str!("../../tests/fixtures/standards/rfc8032-ed25519-test2/public_key.hex"),
        32,
    );
    let message = hex_fixture(
        include_str!("../../tests/fixtures/standards/rfc8032-ed25519-test2/message.hex"),
        1,
    );
    let signature = hex_fixture(
        include_str!("../../tests/fixtures/standards/rfc8032-ed25519-test2/signature.hex"),
        64,
    );
    UnparsedPublicKey::new(&ED25519, key)
        .verify(&message, &signature)
        .expect("RFC 8032 section 7.1 TEST 2 must verify");
}

#[test]
fn nist_mldsa65_siggen_tg3_tc45() {
    let key = hex_fixture(
        include_str!("../../tests/fixtures/standards/nist-mldsa65-tg3-tc45/public_key.hex"),
        1952,
    );
    let message = hex_fixture(
        include_str!("../../tests/fixtures/standards/nist-mldsa65-tg3-tc45/message.hex"),
        3310,
    );
    let signature = hex_fixture(
        include_str!("../../tests/fixtures/standards/nist-mldsa65-tg3-tc45/signature.hex"),
        3309,
    );
    UnparsedPublicKey::new(&ML_DSA_65, key)
        .verify(&message, &signature)
        .expect("NIST ML-DSA-65 pure, empty-context group 3 case 45 must verify");
}
