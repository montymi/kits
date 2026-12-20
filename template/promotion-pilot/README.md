# Disposable promotion pilot

This wrapper is bound to the Railway promotion-pilot staging project and its isolated
Zitadel issuer. It must never be used to configure production Charon or the production network.
The initial mode (PILOT_ACTIVATED=0) serves only an explicit pending-registration status and
refuses all other endpoints. This is not a successful sign-in or authorization test.

Register a real staging project named reference, a public browser client with exact callback
and backchannel logout, a separate gateway client, and allowed/denied disposable principals.
Set the real AUTH_CLIENT_ID, AUTH_PROJECT_ID, AUTH_ORG_ID, GATEWAY_CLIENTS and a sealed random
AUTH_STATE_SECRET, then change PILOT_ACTIVATED to 1. The reference app validates its complete
registration at startup. The test app contains no production credentials and must not be added
to the production catalog.

Deployment from a branch is an exploratory pilot, not protected-main release evidence.
A separate protected-main, immutable image run with all seven real required checks and
independent provider readback is needed before a Hades admission receipt is eligible.
