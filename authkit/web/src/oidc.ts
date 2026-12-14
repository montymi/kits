/**
 * Sign-in with Styx (the owner's apps) or Lethe (a member's), on the server: the authorization
 * code flow with PKCE, as a public client (no secret). A port of authkit (charon
 * authkit/src/authkit/flow.py, tokens.py, bearer.py, zitadel.py), with the same checks:
 *
 * - start: a signed sign-in cookie holds state, nonce and the PKCE verifier (10 minutes);
 * - finish: state matches the cookie, the code is exchanged with the verifier, the ID token is
 *   signed by the pinned issuer, issued to this client (`azp` when it has several audiences),
 *   carries the nonce, comes from the network's players organization, and grants `player` (or
 *   `admin`) on this app's own project; anyone else is turned away;
 * - renew: every 15 minutes a refresh re-reads the roles, so a removed role ends the session;
 * - logout: a back-channel logout token (OIDC Back-Channel Logout 1.0) names the session or
 *   person to sign out;
 * - access token (owner apps): the gateway's token for this app alone (`aud` exactly the
 *   project), from a client named in GATEWAY_CLIENTS, at most 15 minutes long.
 */
import { createHash, randomBytes, timingSafeEqual } from 'node:crypto'
import {
	createRemoteJWKSet,
	jwtVerify,
	type JWTPayload,
	type JWTVerifyGetKey,
} from 'jose'
import { seal, unseal } from './sealed.ts'
import type { Signin } from './signin.ts'

export const LOGIN_TTL_S = 10 * 60
export const RENEW_AFTER_S = 15 * 60
export const ACCESS_MAX_LIFETIME_S = 15 * 60
export const LOGOUT_MAX_AGE_S = 5 * 60
export const LOGOUT_EVENT = 'http://schemas.openid.net/event/backchannel-logout'
const ORG_CLAIM = 'urn:zitadel:iam:user:resourceowner:id'
const LEEWAY_S = 30
const ROLES = { player: 1, admin: 2 } as const
export type Role = keyof typeof ROLES

/** Why a sign-in didn't happen: `no_role` (signed in, not let in) or anything else (`failed`). */
export class SignInFailed extends Error {
	readonly kind: 'failed' | 'no_role' | 'expired'
	constructor(
		message: string,
		kind: 'failed' | 'no_role' | 'expired' = 'failed',
	) {
		super(message)
		this.kind = kind
	}
}

export type Provider = {
	issuer: string
	authorization_endpoint: string
	token_endpoint: string
	jwks_uri: string
	end_session_endpoint?: string
}

export type Auth = {
	app: string
	signin: Signin
	provider: Provider
	redirectUri: string
	stateSecret: Buffer
	keys: JWTVerifyGetKey
	fetch: typeof fetch
}

export type Identity = {
	subject: string
	roles: Role[]
	sessionId: string | null
	refreshToken: string | null
}

export function rolesClaim(projectId: string): string {
	return `urn:zitadel:iam:org:project:${projectId}:roles`
}

/** The known roles in a roles claim (`{"player": {...}}`, or a list of names). */
export function parseRoles(claim: unknown): Role[] {
	const names = Array.isArray(claim)
		? claim
		: claim && typeof claim === 'object'
			? Object.keys(claim)
			: []
	return [
		...new Set(
			names.filter((n): n is Role => typeof n === 'string' && n in ROLES),
		),
	]
}

export function hasRole(roles: Role[], needed: Role): boolean {
	return roles.some((r) => ROLES[r] >= ROLES[needed])
}

/** What a sign-in asks for: who it is, a refresh token, this project's roles, the organization. Never an email. */
export function scopes(s: Signin): string {
	return [
		'openid',
		'offline_access',
		`urn:zitadel:iam:org:project:id:${s.projectId}:aud`,
		'urn:zitadel:iam:org:projects:roles',
		`urn:zitadel:iam:org:id:${s.orgId}`,
	].join(' ')
}

/** The auth service's endpoints from its discovery document, which must name the pinned issuer. */
export async function discover(
	issuer: string,
	get: typeof fetch = fetch,
): Promise<Provider> {
	const res = await get(
		`${issuer.replace(/\/+$/, '')}/.well-known/openid-configuration`,
		{ cache: 'no-store' },
	)
	if (!res.ok) throw new SignInFailed(`discovery answered ${res.status}`)
	const doc = (await res.json()) as Provider
	if (doc.issuer?.replace(/\/+$/, '') !== issuer.replace(/\/+$/, ''))
		throw new SignInFailed('discovery names another issuer')
	for (const k of [
		'authorization_endpoint',
		'token_endpoint',
		'jwks_uri',
	] as const) {
		if (typeof doc[k] !== 'string' || !doc[k].startsWith('https://'))
			throw new SignInFailed(`discovery lacks ${k}`)
	}
	return doc
}

export function remoteKeys(jwksUri: string): JWTVerifyGetKey {
	return createRemoteJWKSet(new URL(jwksUri), { cacheMaxAge: 3600_000 })
}

/** Only a path on this site; anything else (`//host`, `/\host`, a URL) is `/`. */
export function safeReturnTo(value: string | null | undefined): string {
	if (
		!value ||
		!value.startsWith('/') ||
		value.startsWith('//') ||
		value.startsWith('/\\')
	)
		return '/'
	if (/[\r\n\t\\]/.test(value)) return '/'
	return value
}

const token = (n: number) => randomBytes(n).toString('base64url')
const purpose = (a: Auth) => `montymi-login:${a.app}`
const same = (a: string, b: string) =>
	a.length === b.length && timingSafeEqual(Buffer.from(a), Buffer.from(b))

export function startLogin(
	a: Auth,
	returnTo?: string | null,
): { url: string; cookie: string } {
	const state = token(32)
	const nonce = token(32)
	const verifier = token(64)
	const query = new URLSearchParams({
		client_id: a.signin.clientId,
		redirect_uri: a.redirectUri,
		response_type: 'code',
		scope: scopes(a.signin),
		state,
		nonce,
		code_challenge: createHash('sha256').update(verifier).digest('base64url'),
		code_challenge_method: 'S256',
		prompt: 'select_account',
	})
	const cookie = seal(
		a.stateSecret,
		purpose(a),
		{ state, nonce, verifier, return_to: safeReturnTo(returnTo) },
		LOGIN_TTL_S,
	)
	return { url: `${a.provider.authorization_endpoint}?${query}`, cookie }
}

async function tokenRequest(
	a: Auth,
	form: Record<string, string>,
): Promise<Record<string, unknown>> {
	let res: Response
	try {
		res = await a.fetch(a.provider.token_endpoint, {
			method: 'POST',
			headers: {
				'Content-Type': 'application/x-www-form-urlencoded',
				Accept: 'application/json',
			},
			body: new URLSearchParams({ ...form, client_id: a.signin.clientId }),
			cache: 'no-store',
		})
	} catch {
		throw new SignInFailed('token endpoint unreachable')
	}
	if (res.status !== 200)
		throw new SignInFailed(`token endpoint refused (${res.status})`)
	const body = (await res.json().catch(() => null)) as Record<
		string,
		unknown
	> | null
	if (!body || typeof body.id_token !== 'string')
		throw new SignInFailed('no ID token')
	return body
}

async function decode(
	a: Auth,
	jwt: string,
	audience: string,
	required: string[],
): Promise<JWTPayload> {
	if (typeof jwt !== 'string' || !jwt.trim())
		throw new SignInFailed('empty token')
	try {
		const { payload } = await jwtVerify(jwt, a.keys, {
			issuer: a.provider.issuer,
			audience,
			algorithms: ['RS256'],
			clockTolerance: LEEWAY_S,
			requiredClaims: required,
		})
		return payload
	} catch (e) {
		throw new SignInFailed(`token rejected: ${(e as Error).name}`)
	}
}

/** An ID token for this client: with several audiences, it must still have been issued to it. */
async function decodeForClient(
	a: Auth,
	jwt: string,
	required: string[],
): Promise<JWTPayload> {
	const claims = await decode(a, jwt, a.signin.clientId, required)
	if (
		Array.isArray(claims.aud) &&
		claims.aud.length > 1 &&
		claims.azp !== a.signin.clientId
	) {
		throw new SignInFailed('token issued to another client')
	}
	return claims
}

function identity(
	a: Auth,
	claims: JWTPayload,
	body: Record<string, unknown>,
	fallbackRefresh: string | null,
): Identity {
	// Someone from another organization (the owner's admin account) is never a player here.
	if (claims[ORG_CLAIM] !== a.signin.orgId)
		throw new SignInFailed('user from another organization', 'no_role')
	const roles = parseRoles(claims[rolesClaim(a.signin.projectId)])
	if (!hasRole(roles, 'player'))
		throw new SignInFailed('no role in this app', 'no_role')
	const refresh =
		typeof body.refresh_token === 'string' && body.refresh_token
			? body.refresh_token
			: fallbackRefresh
	return {
		subject: claims.sub as string,
		roles,
		sessionId: typeof claims.sid === 'string' ? claims.sid : null,
		refreshToken: refresh,
	}
}

export async function finishLogin(
	a: Auth,
	p: {
		cookie?: string | null
		code?: string | null
		state?: string | null
		error?: string | null
	},
): Promise<{ identity: Identity; returnTo: string }> {
	const login = unseal(a.stateSecret, purpose(a), p.cookie)
	if (!login) throw new SignInFailed('no matching sign-in', 'expired')
	if (p.error || !p.code || !p.state)
		throw new SignInFailed('declined at the provider')
	if (!same(p.state, String(login.state ?? '')))
		throw new SignInFailed('state mismatch')
	const body = await tokenRequest(a, {
		grant_type: 'authorization_code',
		code: p.code,
		code_verifier: String(login.verifier),
		redirect_uri: a.redirectUri,
	})
	const claims = await decodeForClient(a, body.id_token as string, [
		'exp',
		'iat',
		'sub',
		'aud',
		'iss',
	])
	if (
		typeof claims.nonce !== 'string' ||
		!same(claims.nonce, String(login.nonce))
	)
		throw new SignInFailed('nonce mismatch')
	if (typeof claims.sub !== 'string' || !claims.sub)
		throw new SignInFailed('no subject')
	return {
		identity: identity(a, claims, body, null),
		returnTo: safeReturnTo(login.return_to as string),
	}
}

/** Renew at the auth service, re-reading the roles. Throws (kind `no_role`) when the role was removed. */
export async function renew(
	a: Auth,
	subject: string,
	refreshToken: string,
): Promise<Identity> {
	const body = await tokenRequest(a, {
		grant_type: 'refresh_token',
		refresh_token: refreshToken,
	})
	const claims = await decodeForClient(a, body.id_token as string, [
		'exp',
		'iat',
		'sub',
		'aud',
		'iss',
	])
	if (claims.sub !== subject)
		throw new SignInFailed('renewal for another subject')
	return identity(a, claims, body, refreshToken)
}

/** A back-channel logout token: the session (`sid`) or person (`sub`) to sign out. */
export async function logoutNotice(
	a: Auth,
	jwt: string,
	now = Date.now() / 1000,
): Promise<{
	subject: string | null
	sessionId: string | null
	tokenId: string
}> {
	const claims = await decodeForClient(a, jwt, [
		'iat',
		'aud',
		'iss',
		'jti',
		'events',
	])
	const events = claims.events as Record<string, unknown> | undefined
	if (!events || typeof events !== 'object' || !(LOGOUT_EVENT in events))
		throw new SignInFailed('not a logout token')
	if ('nonce' in claims)
		throw new SignInFailed('a logout token carries no nonce')
	if (!claims.sub && !claims.sid)
		throw new SignInFailed('names neither subject nor session')
	if (typeof claims.iat !== 'number' || claims.iat < now - LOGOUT_MAX_AGE_S)
		throw new SignInFailed('logout token too old')
	return {
		subject: typeof claims.sub === 'string' ? claims.sub : null,
		sessionId: typeof claims.sid === 'string' ? claims.sid : null,
		tokenId: String(claims.jti),
	}
}

/** The gateway's access token for this app alone (charon docs/contracts/gateway-tokens.md). */
export async function verifyAccessToken(
	a: Auth,
	jwt: string,
	clients: string[],
): Promise<{ subject: string; roles: Role[]; client: string }> {
	if (clients.length === 0)
		throw new SignInFailed('no gateway client is trusted')
	const claims = await decode(a, jwt, a.signin.projectId, [
		'exp',
		'iat',
		'sub',
		'aud',
		'iss',
		'client_id',
	])
	const aud = Array.isArray(claims.aud) ? claims.aud : [claims.aud]
	if (aud.length !== 1 || aud[0] !== a.signin.projectId)
		throw new SignInFailed('audience is not exactly this app')
	if (
		typeof claims.client_id !== 'string' ||
		!clients.includes(claims.client_id)
	)
		throw new SignInFailed('untrusted client')
	const lifetime =
		typeof claims.exp === 'number' && typeof claims.iat === 'number'
			? claims.exp - claims.iat
			: Infinity
	if (lifetime > ACCESS_MAX_LIFETIME_S)
		throw new SignInFailed('lifetime too long')
	if (typeof claims.sub !== 'string' || !claims.sub)
		throw new SignInFailed('no subject')
	return {
		subject: claims.sub,
		roles: parseRoles(claims[rolesClaim(a.signin.projectId)]),
		client: claims.client_id,
	}
}
