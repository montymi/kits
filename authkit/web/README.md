# @montymi/authkit

The TypeScript half of [authkit](../README.md): sign-in against the montymi network for apps that
are not Python (a Next.js app, a script). Same kit, same version, released together with the
Python package, and held to the same contract by the same signed test vectors.

| Module | For |
|---|---|
| `@montymi/authkit/signin` | An admitted app's sign-in settings, read from Charon and checked: the signed document, the catalog key delegation, the pinned issuer. `readSignin`, `checkSignin`, `ConfigError`. |
| `@montymi/authkit/oidc` | The sign-in flow: PKCE, state and nonce, the token exchange, ID-token and gateway-token checks, back-channel logout notices, renewal. |
| `@montymi/authkit/sessions` | Server-side sessions: the cookie holds a random token, the store holds its hash. `SessionStore`, `MemorySessions`, `PostgresSessions` (any `{ query }` handle, node-postgres fits). |
| `@montymi/authkit/sealed` | Signed, expiring values for the short-lived login cookie. |
| `@montymi/authkit/id` | The one app-id rule and slug. |

It ships compiled JavaScript with type declarations (and the TypeScript source beside it), so plain
Node, a script and any bundler can import it; Node will not strip types from files inside
`node_modules`, which is why the source alone would not do.

```sh
npm install https://github.com/montymi/kits/releases/download/authkit-v0.4.0/montymi-authkit-0.4.0.tgz
```

npm records the tarball's integrity in `package-lock.json`; compare it with the release's
`SHA256SUMS` when you first add it.

## The contract

`signin.ts` is a port of the Python authkit's `network.py`: it must accept and refuse exactly what
that does. `tests/vectors.test.ts` runs every case in `../tests/vectors/signin.json`, the file
Charon's Rust code writes and the Python tests read, so a disagreement between the two languages
is a failing test here. Breaking the issuer pin fails two of them.

## Develop

```sh
npm install && npm test   # vitest, then a plain-Node import of the built package
```
