// The one id rule and slug, shared by the sign-in check and the apps that build on it.
import assert from 'node:assert/strict'
import { test } from 'vitest'
import { APP_ID, appIdFrom, slug } from '../src/id.ts'

test('an id is made from a name only when it fits the rule', () => {
	assert.equal(appIdFrom('Bird Log!'), 'bird-log')
	assert.equal(appIdFrom('Café Ünder'), 'cafe-under')
	assert.equal(appIdFrom('42 Birds'), 'birds')
	assert.equal(appIdFrom('my_site.v2'), 'my-site-v2')
	assert.equal(appIdFrom('x'), '')
	assert.equal(appIdFrom('!!'), '')
	const long = appIdFrom('a'.repeat(29) + '-bcd')
	assert.ok(APP_ID.test(long) && long.length <= 31 && !long.endsWith('-'))
})

test('a slug keeps letters and digits, drops accents and trims dashes', () => {
	assert.equal(slug('  Ünder the Sea  ', 70), 'under-the-sea')
	assert.equal(slug('abc-def', 4), 'abc')
})
