# kits

The libraries every app on the montymi network shares, one folder each. They're built for that
network and published so apps can install them without access to anything private. They're
offered as they are, with no support; see [SECURITY.md](SECURITY.md) to report a problem.

| Kit | Package | What it does |
|---|---|---|
| [authkit](authkit/) | `montymi-authkit` | Sign-in, browser sessions and role checks against the network's identity provider |
| [cryptokit](cryptokit/) | `montymi-cryptokit` | Opt-in experimental hybrid-proof verification and shared Python/Rust conformance; caller policy remains separate |
| [observationkit](observationkit/) | `montymi-observationkit` | Shared bounded request/action telemetry with ASGI, Django and Flask adapters |
| [langkit](langkit/) | `montymi-langkit` | The language contract: grammar, check, run, versions and idempotency |
| [coachkit](coachkit/) | `montymi-coachkit`, `@montymi/coachkit` | A coach for any skill: spaced practice, training blocks, a daily plan, a push reminder; server and screens |
| [designkit](designkit/) | `@montymi/designkit` | The design system and reusable next-template configurator: components, tokens, palettes, typography, layout, and JSON import/export |

## Installing

Each release is a GitHub release here, tagged `<kit>-v<version>`. Its wheel has a SHA-256 in
`SHA256SUMS` and a build provenance attestation. Install it by URL with its hash, so the bytes
can't change under you:

```
montymi-authkit @ https://github.com/montymi/kits/releases/download/authkit-v0.2.0/montymi_authkit-0.2.0-py3-none-any.whl --hash=sha256:<from SHA256SUMS>
```

A browser kit is an npm tarball on the same release. Name its URL in `package.json`; `npm install`
records the tarball's integrity hash in `package-lock.json`, and `npm ci` refuses a file that no
longer matches it:

```json
"@montymi/designkit": "https://github.com/montymi/kits/releases/download/designkit-v0.1.0/montymi-designkit-0.1.0.tgz"
```

Compare it with `SHA256SUMS` when you first add it. Check the provenance with
`gh attestation verify <wheel or tarball> --repo montymi/kits`.

### From the private registry

Every release is also published, byte for byte, to a private registry (Google Artifact Registry,
project `montymi-kits`, region `us-east4`). A build that holds a read credential installs by name
and version, and keeps the same hash:

```
--index-url https://pypi.org/simple/
--extra-index-url https://us-east4-python.pkg.dev/montymi-kits/kits-python/simple/
montymi-authkit==0.7.0 --hash=sha256:<from SHA256SUMS>
```

```
@montymi:registry=https://us-east4-npm.pkg.dev/montymi-kits/kits-npm/
```

The first block goes in a requirements file and the second in `.npmrc`. With `--hash` on every
line, pip refuses a file from either index that is not the one pinned.

## Releasing

Push a tag `<kit>-v<version>` matching the kit's `pyproject.toml` and `package.json` (coachkit has
both and they must agree). `scripts/kit.sh check|test|build <kit>` is what CI and the release run,
so you can run them yourself. The release workflow tests and builds it, then waits for the owner's approval (the `release` environment) before it
attests the files and publishes the release.

AuthKit and CryptoKit additionally run the shared, hash-locked
`cryptokit/ci/conformance.sh` gate against the exact candidate wheels. CryptoKit's
build uses that helper's locked environment. The protected release publishes those
tested bytes; the verification job checks published checksums and attestations and
reruns conformance. See [CryptoKit](cryptokit/README.md) for its experimental profile,
consumer requirements and production integration boundaries.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to propose a change and what it needs before review.
