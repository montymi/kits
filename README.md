# kits

The libraries every app on the montymi network shares, one folder each. They're built for that
network and published so apps can install them without access to anything private. They're
offered as they are, with no support; see [SECURITY.md](SECURITY.md) to report a problem.

| Kit | Package | What it does |
|---|---|---|
| [authkit](authkit/) | `montymi-authkit` | Sign-in, browser sessions and role checks against the network's identity provider |
| [langkit](langkit/) | `montymi-langkit` | The language contract: grammar, check, run, versions and idempotency |

## Installing

Each release is a GitHub release here, tagged `<kit>-v<version>`. Its wheel has a SHA-256 in
`SHA256SUMS` and a build provenance attestation. Install it by URL with its hash, so the bytes
can't change under you:

```
montymi-authkit @ https://github.com/montymi/kits/releases/download/authkit-v0.2.0/montymi_authkit-0.2.0-py3-none-any.whl --hash=sha256:<from SHA256SUMS>
```

Check the provenance with `gh attestation verify <wheel> --repo montymi/kits`.

## Releasing

Push a tag `<kit>-v<version>` matching the kit's `pyproject.toml`. The release workflow tests
and builds it, then waits for the owner's approval (the `release` environment) before it
attests the files and publishes the release.
