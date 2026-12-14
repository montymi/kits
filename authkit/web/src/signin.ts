/**
 * An admitted or published app's sign-in ids, read from Charon instead of copied by hand. A port
 * of authkit's `network.py` (charon/authkit/src/authkit/network.py): it must accept and refuse
 * exactly what that does, which `tests/network/vectors.test.ts` checks against the examples
 * Charon signs (`tests/network/vectors/signin.json`).
 *
 * 1. `<charon>/catalog-delegation.json` is a key delegation for `connect-catalog`, signed by the
 *    network key the app pins (never taken from Charon), for Charon's DID, and current. It
 *    names the catalog key.
 * 2. The sign-in document's `type` is `montymi-app-signin`, checked first; it names that catalog
 *    key and that DID, and its `signature` verifies with that key.
 * 3. It is for this app at this app's own address, and it has not expired. A member's app that
 *    doesn't know its id asks by address alone and takes the id the document names: the address
 *    is what binds it, since the issuer's client redirects only there.
 * 4. It names the issuer the app pins: Styx for the owner's apps, Lethe for a member's published
 *    app. The issuer decides whose tokens the app believes, so it is never taken from Charon.
 *
 * Anything else throws `ConfigError`, and sign-in stays closed (tried again later).
 */
import { createPublicKey, verify } from 'node:crypto'
import { APP_ID } from './id.ts'

export const SIGNIN_TYPE = 'montymi-app-signin'
export const SIGNIN_FORMAT = 1
export const DELEGATION_TYPE = 'montymi-key-delegation'
export const PURPOSE = 'connect-catalog'
export const CLOCK_SKEW_S = 300
export const CHARON_URL = 'https://charon.montymi.com'
export const STYX_ISSUER = 'https://styx.montymi.com'
export const LETHE_ISSUER = 'https://lethe.montymi.com'
/** The montymi network key (public): what Charon's catalog key is certified by. */
export const NETWORK_KEY = 'ed25519:CEgriTlrmJyM21iIAadlX04YJBKPwiI8KkRys246VgU'

export class ConfigError extends Error {}

/** Where the app's address stands at Charon when it has no document yet. */
export const STATUSES = [
	'none',
	'waiting',
	'setting_up',
	'expired',
	'not_approved',
	'unpublished',
] as const
export type Status = (typeof STATUSES)[number]

/** No sign-in yet, and Charon said why (a hint for the page; it never opens anything). */
export class NotYet extends ConfigError {
	status: Status
	constructor(status: Status) {
		super(`Charon has no sign-in for this address yet (${status})`)
		this.status = status
	}
}

export type Signin = {
	/** The app's id, as Charon gave it out. */
	app: string
	issuer: string
	clientId: string
	projectId: string
	orgId: string
	expiresAt: number
}

type Json = null | boolean | number | string | Json[] | { [key: string]: Json }

/** Code-point order, as Rust and Python sort keys (never UTF-16 units, never numbers first). */
function byCodePoint(a: string, b: string): number {
	const x = Array.from(a)
	const y = Array.from(b)
	for (let i = 0; i < Math.min(x.length, y.length); i++) {
		const d = x[i].codePointAt(0)! - y[i].codePointAt(0)!
		if (d !== 0) return d
	}
	return x.length - y.length
}

function encode(value: Json): string {
	if (value === null || typeof value !== 'object') {
		if (
			typeof value === 'number' &&
			!Number.isSafeInteger(value) &&
			Number.isInteger(value)
		) {
			throw new ConfigError('a number too large to sign exactly')
		}
		return JSON.stringify(value)
	}
	if (Array.isArray(value)) return `[${value.map(encode).join(',')}]`
	const keys = Object.keys(value).sort(byCodePoint)
	return `{${keys.map((k) => `${JSON.stringify(k)}:${encode(value[k])}`).join(',')}}`
}

/**
 * The bytes Charon signs: keys sorted by code point at every level, no spaces, text as UTF-8
 * with only JSON's own escapes. (`JSON.stringify` escapes no more than Rust and Python do with
 * `ensure_ascii=False`: quotes, backslashes and control characters; U+2028 passes as is.)
 */
export function canonicalJson(value: unknown): Buffer {
	return Buffer.from(encode(value as Json), 'utf8')
}

function unb64(text: string): Buffer {
	return Buffer.from(text, 'base64url')
}

function publicKey(keyId: unknown) {
	if (typeof keyId !== 'string' || !keyId.startsWith('ed25519:'))
		throw new ConfigError('not an ed25519 key')
	const raw = unb64(keyId.slice('ed25519:'.length))
	if (raw.length !== 32) throw new ConfigError('not an ed25519 key')
	return createPublicKey({
		key: { kty: 'OKP', crv: 'Ed25519', x: raw.toString('base64url') },
		format: 'jwk',
	})
}

type Doc = Record<string, unknown>

/** `doc`'s signature, over the canonical JSON of every other field, verifies with `keyId`. */
export function checkSignature(doc: unknown, keyId: string): void {
	if (
		!doc ||
		typeof doc !== 'object' ||
		Array.isArray(doc) ||
		typeof (doc as Doc).signature !== 'string'
	) {
		throw new ConfigError('not signed')
	}
	const { signature, ...unsigned } = doc as Doc
	const key = publicKey(keyId)
	let ok = false
	try {
		ok = verify(null, canonicalJson(unsigned), key, unb64(signature as string))
	} catch {
		ok = false
	}
	if (!ok) throw new ConfigError('the signature does not match')
}

/** Charon's DID for its URL: did:web:<host>, with %3A<port> for a port. */
export function didWeb(url: string): string {
	const u = new URL(url)
	return `did:web:${u.hostname.toLowerCase()}${u.port ? `%3A${u.port}` : ''}`
}

const isInt = (v: unknown): v is number =>
	typeof v === 'number' && Number.isInteger(v)

/** The catalog key `networkKey` certifies in delegation `doc` for `did`, at `now` (seconds). */
export function catalogKey(
	doc: unknown,
	networkKey: string,
	did: string,
	now: number,
): string {
	const d = doc as Doc
	if (
		!d ||
		typeof d !== 'object' ||
		d.type !== DELEGATION_TYPE ||
		d.version !== 1
	) {
		throw new ConfigError('not a key delegation')
	}
	if (d.purpose !== PURPOSE)
		throw new ConfigError('the delegation is not for the Connect catalog')
	if (d.network_key !== networkKey)
		throw new ConfigError('the delegation is signed by another network key')
	checkSignature(d, networkKey)
	if (d.did !== did) throw new ConfigError('the delegation is for another DID')
	if (!isInt(d.not_after) || now >= d.not_after)
		throw new ConfigError('the delegation has expired')
	if (!isInt(d.created) || d.created > now + CLOCK_SKEW_S)
		throw new ConfigError('the delegation is not valid yet')
	const key = d.log_key
	publicKey(key)
	if (key === networkKey)
		throw new ConfigError('the catalog key is the network key')
	return key as string
}

function requireHttps(name: string, url: string): void {
	let u: URL
	try {
		u = new URL(url)
	} catch {
		throw new ConfigError(`${name} must be an https URL`)
	}
	const local =
		u.hostname === 'localhost' ||
		u.hostname.endsWith('.localhost') ||
		u.hostname === '127.0.0.1'
	if (!(u.protocol === 'https:' || (u.protocol === 'http:' && local))) {
		throw new ConfigError(
			`${name} must be an https URL (http only for localhost)`,
		)
	}
}

const trimSlash = (s: string) => s.replace(/\/+$/, '')

/** The sign-in settings in `doc` if it is this app's, signed with `key`, naming `issuer`. */
export function checkSignin(
	doc: unknown,
	key: string,
	did: string,
	app: string | null,
	url: string,
	now: number,
	issuer: string,
): Signin {
	const d = doc as Doc
	if (!d || typeof d !== 'object' || d.type !== SIGNIN_TYPE)
		throw new ConfigError("not an app's sign-in document")
	if (d.signin !== SIGNIN_FORMAT)
		throw new ConfigError('a sign-in document format this kit does not read')
	if (d.catalog_key !== key)
		throw new ConfigError(
			'signed by another key than the certified catalog key',
		)
	checkSignature(d, key)
	if (d.network !== did)
		throw new ConfigError('a sign-in document for another network')
	if (app === null) {
		if (typeof d.app !== 'string' || !APP_ID.test(d.app))
			throw new ConfigError('the sign-in document names no app')
	} else if (d.app !== app)
		throw new ConfigError(
			`a sign-in document for ${JSON.stringify(d.app)}, not ${app}`,
		)
	if (d.url !== trimSlash(url))
		throw new ConfigError(`a sign-in document for another address than ${url}`)
	if (!isInt(d.issued_at) || !isInt(d.expires_at))
		throw new ConfigError('no lifetime')
	if (d.issued_at > now + CLOCK_SKEW_S)
		throw new ConfigError('issued in the future')
	if (now >= d.expires_at) throw new ConfigError('expired')
	const fields = ['issuer', 'client_id', 'project_id', 'org_id'].map(
		(k) => d[k],
	)
	if (!fields.every((v) => typeof v === 'string' && v.trim()))
		throw new ConfigError('the sign-in document lacks an id')
	const [iss, clientId, projectId, orgId] = fields as string[]
	requireHttps('issuer', iss)
	if (trimSlash(iss) !== trimSlash(issuer))
		throw new ConfigError(`names issuer ${iss}, not the pinned ${issuer}`)
	return {
		app: d.app as string,
		issuer: iss,
		clientId,
		projectId,
		orgId,
		expiresAt: d.expires_at,
	}
}

/** This app's sign-in settings from Charon, checked (module doc). */
export async function readSignin(opts: {
	/** Null: found by address alone (a member's app; Charon gives the id out). */
	app: string | null
	url: string
	networkKey: string
	issuer: string
	charonUrl?: string
	fetch?: typeof fetch
	now?: number
}): Promise<Signin> {
	const base = trimSlash(opts.charonUrl ?? CHARON_URL)
	requireHttps('charon_url', base)
	publicKey(opts.networkKey)
	const get = opts.fetch ?? fetch
	const now = opts.now ?? Date.now() / 1000
	async function read(path: string): Promise<unknown> {
		let res: Response
		try {
			res = await get(base + path, { redirect: 'manual', cache: 'no-store' })
		} catch {
			throw new ConfigError(`could not reach Charon at ${base}`)
		}
		if (res.status === 404) {
			const said = (await res.json().catch(() => null)) as Doc | null
			const status = said?.status
			if (
				said?.type === 'montymi-app-signin-status' &&
				STATUSES.includes(status as Status)
			)
				throw new NotYet(status as Status)
			throw new ConfigError(
				`Charon has no sign-in for ${opts.app ?? opts.url} yet (is it admitted or published?)`,
			)
		}
		if (res.status !== 200)
			throw new ConfigError(`Charon answered ${res.status}`)
		try {
			return await res.json()
		} catch {
			throw new ConfigError("Charon's answer is not JSON")
		}
	}
	const did = didWeb(base)
	const key = catalogKey(
		await read('/catalog-delegation.json'),
		opts.networkKey,
		did,
		now,
	)
	// Naming its own address is how an app that isn't public is found; without an id, the
	// address alone finds it.
	const at = encodeURIComponent(trimSlash(opts.url))
	const doc = await read(
		opts.app === null
			? `/.well-known/montymi/signin?url=${at}`
			: `/.well-known/montymi/apps/${encodeURIComponent(opts.app)}/signin?url=${at}`,
	)
	return checkSignin(doc, key, did, opts.app, opts.url, now, opts.issuer)
}
