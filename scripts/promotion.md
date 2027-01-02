# Shared promotion evidence

Kits owns one reusable CI workflow, pinned by consuming apps. Charon independently collects
provider observations and verifies the evidence. Hades governs admission and binds fresh
operator receipts to passkey approval. No app, CI job or MCP caller writes those receipts.

The workflow accepts only protected `main`. Configure `promotion-tests` with an independently
provisioned, disposable `PROMOTION_TEST_CONTEXT` (JSON containing `kind: disposable`, issuer,
tenant ID and test principals), and `promotion` with required owner reviewers for signing.
No production credentials belong in either test programs or the candidate image. The signing
job runs trusted pinned Kits code only and never executes candidate code.

The builder pushes `ghcr.io/<caller repo>:promotion-<exact SHA>` and records its immutable
registry digest. It observes the image filesystem without starting it, then runs every check
in a new container of that same digest. Registry/OIDC credentials stay outside those containers.
Check output is bounded and is not published. A failed/omitted/skipped/timed-out check produces
no passing artifact; retries withdraw stale local output and clean up named containers.

Each app supplies reviewed `.github/promotion.json`:

```json
{
  "origin": "https://pilot.montymi.com",
  "dockerfile": "Dockerfile",
  "authkit_path": "/opt/venv/lib/python3.13/site-packages/authkit",
  "config_path": "/app/public-config.json",
  "manifest_path": "/app/entry.json",
  "commands": {
    "authkit": {"argv": ["python3", "/checks/run.py", "authkit"], "timeout_s": 120},
    "signed_out": {"argv": ["python3", "/checks/run.py", "signed_out"], "timeout_s": 120},
    "authenticated": {"argv": ["python3", "/checks/run.py", "authenticated"], "timeout_s": 120},
    "pkce": {"argv": ["python3", "/checks/run.py", "pkce"], "timeout_s": 120},
    "logout": {"argv": ["python3", "/checks/run.py", "logout"], "timeout_s": 120},
    "revoked": {"argv": ["python3", "/checks/run.py", "revoked"], "timeout_s": 120}
  }
}
```

The image contains the real check programs, canonical non-secret effective-settings JSON and
canonical catalog-entry JSON. Each program executes its actual checks and emits exactly
`{"check":"<name>","outcome":"success","skipped":0}` after passing. Empty success or any
skipped test is refused. Operator review must establish the test programs' meaning; an
attestation alone cannot prove arbitrary code correct. Cover signed-out, allowed/role-denied
access, real S256 PKCE, logout and revoked-role behavior using the disposable tenant.

The seventh check is the actual image build. `promotion.json` binds all seven successes to
the source revision, image digest, actual installed AuthKit tree (including vendored copies),
manifest and non-secret configuration digests. The separate signer validates its fixed schema
and exact source before attesting those bytes. Charon must pin both the reusable workflow's
identity and exact reviewed revision, and reject self-hosted attestations.

Before adoption, independently establish the actual provider deployment and effective
production settings, immutable secret version references, installed kit and manifest, plus
tenant/project/browser/gateway client IDs, exact redirects/logout, roles and PKCE for new,
reused and seeded clients. Operator-reviewed inputs live outside app/CI control. Keep the
receipt directory owner-controlled and read-only in Hades. Missing, stale, substituted or
changed proof refuses at approval/apply/retry. Rollback preserves live revocations/sessions.

This source change is not a completed live pilot. Test a disposable staging app, including
partial provisioning failure/retry, admission, denied access, promotion and rollback. Only
after staging validation and an authenticated provider plan may the owner activate strict
production enforcement. Explicitly adopt the shared path across all affected apps, including
Manager/Sesh vendored copies. Do not reopen #71.
