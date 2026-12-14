// The sign-in flow's own guards, with a provider that would say yes to anything: a check that is
// missing here is a check nothing else in the flow makes up for.
import assert from 'node:assert/strict'
import { test } from 'vitest'
import { finishLogin, type Auth, SignInFailed, startLogin } from '../src/oidc.ts'

function auth() {
	const calls: string[] = []
	const a: Auth = {
		app: 'bird-log',
		signin: {
			app: 'bird-log',
			issuer: 'https://idp.example',
			clientId: 'client',
			projectId: 'project',
			orgId: 'org',
			expiresAt: 0,
		},
		provider: {
			issuer: 'https://idp.example',
			authorization_endpoint: 'https://idp.example/authorize',
			token_endpoint: 'https://idp.example/token',
			jwks_uri: 'https://idp.example/keys',
		},
		redirectUri: 'https://app.example/api/auth/callback',
		stateSecret: Buffer.alloc(32, 7),
		keys: (async () => {
			throw new Error('no keys')
		}) as unknown as Auth['keys'],
		fetch: (async (url: string | URL | Request) => {
			calls.push(String(url))
			return new Response('{}', { status: 200 })
		}) as typeof fetch,
	}
	return { a, calls }
}

test('a callback whose state is not the one we sent never reaches the token endpoint', async () => {
	const { a, calls } = auth()
	const { cookie } = startLogin(a, '/')
	await assert.rejects(
		finishLogin(a, { cookie, code: 'code-1', state: 'forged' }),
		(e) => e instanceof SignInFailed && /state mismatch/.test(e.message),
	)
	assert.deepEqual(calls, [], 'no code was exchanged for a forged state')
})

test('a callback with no login cookie is turned away as expired', async () => {
	const { a, calls } = auth()
	await assert.rejects(
		finishLogin(a, { cookie: null, code: 'c', state: 's' }),
		(e) => e instanceof SignInFailed && e.kind === 'expired',
	)
	assert.deepEqual(calls, [])
})

test('a provider error or a missing code is a declined sign-in, not an exchange', async () => {
	const { a, calls } = auth()
	const { cookie } = startLogin(a, '/')
	await assert.rejects(finishLogin(a, { cookie, error: 'access_denied', state: 's' }))
	await assert.rejects(finishLogin(a, { cookie, state: 's' }))
	assert.deepEqual(calls, [])
})
