// The TypeScript sign-in check agrees with Charon on every signed example: the same file Charon's
// tests write (auth-mcp/tests/signin_vectors.rs) and the Python authkit runs
// (authkit/tests/test_vectors.py), one copy, here in authkit/tests/vectors.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'vitest'
import {
	catalogKey,
	checkSignin,
	ConfigError,
	NotYet,
	readSignin,
} from '../src/signin.ts'

const V = JSON.parse(
	readFileSync(new URL('../../tests/vectors/signin.json', import.meta.url), 'utf8'),
)

for (const c of V.cases) {
	test(`${c.accept ? 'accepts' : 'refuses'}: ${c.name}`, () => {
		const key = catalogKey(V.delegation, V.network_key, V.did, V.now)
		const check = () =>
			checkSignin(c.doc, key, V.did, V.app, V.url, V.now, V.issuer)
		if (c.accept) assert.equal(check().clientId, c.doc.client_id)
		else assert.throws(check, ConfigError)
	})
}

// Found by address alone (a member's fork, no id): every refusal still holds, except naming
// another app, since the id is Charon's to give and the address is what binds the document.
for (const c of V.cases) {
	const accept = c.accept || c.name === "another app's"
	test(`by address ${accept ? 'accepts' : 'refuses'}: ${c.name}`, () => {
		const key = catalogKey(V.delegation, V.network_key, V.did, V.now)
		const check = () =>
			checkSignin(c.doc, key, V.did, null, V.url, V.now, V.issuer)
		if (accept) assert.equal(check().app, c.doc.app)
		else assert.throws(check, ConfigError)
	})
}

/** A Charon that answers the delegation and `signin`, recording what was asked. */
function charon(signin: { status: number; body: unknown }) {
	const asked: string[] = []
	const fetch = (async (url: string) => {
		asked.push(url)
		if (url.endsWith('/catalog-delegation.json'))
			return Response.json(V.delegation)
		return Response.json(signin.body, { status: signin.status })
	}) as typeof globalThis.fetch
	return { asked, fetch }
}

const read = (fetch: typeof globalThis.fetch, app: string | null) =>
	readSignin({
		app,
		url: V.url,
		networkKey: V.network_key,
		issuer: V.issuer,
		charonUrl: V.charon_url,
		fetch,
		now: V.now,
	})

test('a fork with no id asks by its address and takes the id Charon signed', async () => {
	const ok = V.cases.find(
		(c: { name: string }) => c.name === "charon's own document",
	)
	const c = charon({ status: 200, body: ok.doc })
	const got = await read(c.fetch, null)
	assert.equal(got.app, V.app)
	assert.equal(
		c.asked[1],
		`${V.charon_url}/.well-known/montymi/signin?url=${encodeURIComponent(V.url)}`,
	)
	// With an id, it asks by id, as before.
	const byId = charon({ status: 200, body: ok.doc })
	await read(byId.fetch, V.app)
	assert.ok(byId.asked[1].includes(`/apps/${V.app}/signin?url=`))
})

test("Charon's status comes back as NotYet; anything else is a plain refusal", async () => {
	const said = charon({
		status: 404,
		body: { type: 'montymi-app-signin-status', url: V.url, status: 'waiting' },
	})
	await assert.rejects(read(said.fetch, null), (e: unknown) => {
		assert.ok(e instanceof NotYet)
		assert.equal((e as NotYet).status, 'waiting')
		return true
	})
	for (const body of [
		{ type: 'montymi-app-signin-status', status: 'open-sesame' },
		{ status: 'waiting' },
		'not found',
	]) {
		await assert.rejects(
			read(charon({ status: 404, body }).fetch, null),
			(e: unknown) => {
				assert.ok(e instanceof ConfigError && !(e instanceof NotYet))
				return true
			},
		)
	}
})
