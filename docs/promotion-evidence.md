# Reusable promotion evidence (pilot)

This workflow is a CI evidence producer, not a deployment verifier or Hades receipt writer.
Call it from a reviewed app's protected-main `.github/workflows/promotion.yml`, pinned to
the immutable Kits commit. Configure a protected `promotion` environment in the caller
repository with required owner review and protected main deployment restrictions before
using it. Do not grant the CI job production provider access.

The caller must execute seven real, separately reviewed jobs named exactly
`build`, `authkit`, `signed_out`, `authenticated`, `pkce`, `logout`, and `revoked`
against the same immutable image and disposable test tenant. The build job must upload
`release.json` as artifact `promotion-candidate-${{ github.run_attempt }}`. The canonical
release object contains revision, origin, image, authkit, manifest and config; the four
digests are SHA-256 values. Never include secret values; approved runtime settings and
provider observation remain separate operator inputs. Require all seven jobs in the caller's
`needs` list; the reusable job additionally verifies job names, revision and successful
conclusions through the GitHub API for the exact attempt.

`authkit.release_evidence.package_digest` matches the existing Charon tree digest over a
cold immutable package tree, including vendored installations. It is descriptive, not
proof of the identity or provenance of the deployment. Do not change the digest algorithm
without coordinating Charon.

Before enabling enforcement: Charon must explicitly pin the reusable signer identity
and immutable workflow SHA, independently verify the deployed provider image and runtime
config against approved inputs, and test receipt publication in staging. This PR does
not modify the existing verifier's trust policy or enable Hades enforcement.
