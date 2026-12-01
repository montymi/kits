# Security

Report a vulnerability privately through GitHub's "Report a vulnerability" on this repository.
Please don't open a public issue for it.

## The floor

The lowest version of each kit an app may run. A release that fixes a security problem raises
it, and the network checks running apps against it.

| Kit | Floor | Why |
|---|---|---|
| authkit | 0.2.0 | `network.signin` pins Styx's issuer and finds a non-public app only by its address; `unguarded_routes` checks routes inside included routers |
