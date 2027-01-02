# Published public verification fixtures

These are two positive primitive verification cases, shared unchanged by the
Python and Rust tests. They exercise the installed cryptography and AWS-LC
backends. They do not establish hybrid-profile standardization, certification,
independent audit, authorization behavior or production readiness.

Only public keys, messages and signatures are retained. The hex files render the
original decoded bytes in lowercase with line wrapping. Private-key fields from
the upstream test data are omitted. `manifest.json` records the exact case IDs,
source references, file identities, byte lengths and SHA256 digests. CI reads the
committed fixtures and does not retrieve or regenerate upstream vectors.

## Ed25519

The fixture is **TEST 2** in [RFC 8032, section 7.1](https://www.rfc-editor.org/rfc/rfc8032.html#section-7.1),
published January 2017. It signs the single byte `72` using ordinary Ed25519.
Whitespace in the RFC's displayed hex was removed without changing the bytes.

Copyright (c) 2017 IETF Trust and the persons identified as the document authors.
All rights reserved. The source document's copyright notice refers to
[BCP 78](https://www.rfc-editor.org/info/bcp78) and the
[IETF Trust Legal Provisions](https://trustee.ietf.org/license-info/).
The vector is attributed to Simon Josefsson and Ilari Liusvaara's RFC; its section
7.1 also identifies the original Ed25519 test-vector sources.

## ML-DSA-65

The National Institute of Standards and Technology (NIST) is the source of this
fixture. It is from `usnistgov/ACVP-Server` at commit
`c719d09ba78c58c8a2083f0967c23fafb2e088bc`, file
`gen-val/json-files/ML-DSA-sigGen-FIPS204/internalProjection.json`, group **3**,
case **45**. The signature also matches group 3 / case 45 in the separate
`expectedResults.json` at that same commit. Both file identities and SHA256
digests are in the manifest.

This published signature-generation answer is used as a verification input.
The source group specifies ML-DSA-65, the external signature interface, pure mode,
and no external mu. The case has an empty context. No message or context bytes
were added, removed, or reinterpreted for the verifier.

Extraction on 2026-12-20 retained only those three public byte strings, rendered
them as hex, and added the manifest and conformance tests. The upstream fixture
generation/signing code is not copied or run here. The complete upstream NIST
notice is preserved in `NIST-LICENSE.txt`, copied from the
[pinned repository README](https://github.com/usnistgov/ACVP-Server/blob/c719d09ba78c58c8a2083f0967c23fafb2e088bc/README.md#license).
