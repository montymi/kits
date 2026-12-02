# Security

Report a vulnerability privately through GitHub's "Report a vulnerability" on this repository.
Please don't open a public issue for it.

## The floor

The lowest version of each kit an app may run is in [floor.json](floor.json), with why. A release
that fixes a security problem raises it in the same pull request. Each app reports the kits it
runs at `/.well-known/montymi/kits.json`, and the network checks running apps against this file
every day, so an app below the floor is flagged to the network's owner.
