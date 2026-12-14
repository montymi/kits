/**
 * Sessions, kept on the server so that a sign-out at Styx or Lethe really signs the person out
 * here: the back-channel logout names a session (`sid`) or a person, and this store ends it. A
 * cookie alone couldn't: nothing on the server would know to refuse it.
 *
 * The browser holds a random token; the store keeps only its SHA-256, with the person's subject,
 * roles, the auth service's session id and refresh token (server-side only, never in a cookie).
 */
import { createHash, randomBytes } from 'node:crypto'
import type { Identity, Role } from './oidc.ts'

export const SESSION_TTL_S = 7 * 24 * 3600

export type Session = {
	subject: string
	roles: Role[]
	sessionId: string | null
	refreshToken: string | null
	checkedAt: number
	expiresAt: number
}

export interface SessionStore {
	create(tokenHash: string, s: Session): Promise<void>
	find(tokenHash: string): Promise<Session | null>
	/** After a renewal: new roles and refresh token, if the old refresh token is still the one held. */
	renewed(
		tokenHash: string,
		previousRefresh: string | null,
		identity: Identity,
		now: number,
	): Promise<boolean>
	end(tokenHash: string): Promise<void>
	endSession(sessionId: string): Promise<number>
	endSubject(subject: string): Promise<number>
	/** True the first time a logout token id is seen (a replay is ignored). */
	firstSighting(tokenId: string, now: number): Promise<boolean>
	/**
	 * The secret that signs the sign-in cookie, when no AUTH_STATE_SECRET is set: made once and
	 * kept. Every instance reads back the one that was kept, never one it made and lost the race
	 * with, so two cold starts agree.
	 */
	stateSecret(): Promise<Buffer>
	/**
	 * A member's app found by address: the app id it first opened with, kept (`id` if none was).
	 * A later document naming another id is refused, so nobody who gets their own app approved
	 * for this address afterwards takes over who is let in here.
	 */
	pinApp(id: string): Promise<string>
}

export function newToken(): { token: string; hash: string } {
	const token = randomBytes(32).toString('base64url')
	return { token, hash: hashToken(token) }
}

export function hashToken(token: string): string {
	return createHash('sha256').update(token).digest('hex')
}

export function sessionFor(identity: Identity, now: number): Session {
	return {
		subject: identity.subject,
		roles: identity.roles,
		sessionId: identity.sessionId,
		refreshToken: identity.refreshToken,
		checkedAt: now,
		expiresAt: now + SESSION_TTL_S,
	}
}

/** For tests and local development without a database. */
export class MemorySessions implements SessionStore {
	rows = new Map<string, Session>()
	seen = new Set<string>()
	async create(h: string, s: Session) {
		this.rows.set(h, { ...s })
	}
	async find(h: string) {
		return this.rows.get(h) ?? null
	}
	async renewed(h: string, previous: string | null, i: Identity, now: number) {
		const s = this.rows.get(h)
		if (!s || s.refreshToken !== previous) return false
		this.rows.set(h, {
			...s,
			roles: i.roles,
			refreshToken: i.refreshToken,
			checkedAt: now,
		})
		return true
	}
	async end(h: string) {
		this.rows.delete(h)
	}
	async endSession(sid: string) {
		let n = 0
		for (const [h, s] of this.rows)
			if (s.sessionId === sid && this.rows.delete(h)) n++
		return n
	}
	async endSubject(sub: string) {
		let n = 0
		for (const [h, s] of this.rows)
			if (s.subject === sub && this.rows.delete(h)) n++
		return n
	}
	secret: Buffer | null = null
	pinned: string | null = null
	async pinApp(id: string) {
		this.pinned ??= id
		return this.pinned
	}
	async stateSecret() {
		this.secret ??= randomBytes(32)
		return this.secret
	}
	async firstSighting(id: string) {
		if (this.seen.has(id)) return false
		this.seen.add(id)
		return true
	}
}

const SCHEMA = `
CREATE TABLE IF NOT EXISTS montymi_sessions (
	token_hash text PRIMARY KEY,
	subject text NOT NULL,
	sid text,
	roles text NOT NULL,
	refresh_token text,
	checked_at bigint NOT NULL,
	expires_at bigint NOT NULL
);
CREATE INDEX IF NOT EXISTS montymi_sessions_sid ON montymi_sessions (sid);
CREATE INDEX IF NOT EXISTS montymi_sessions_subject ON montymi_sessions (subject);
CREATE TABLE IF NOT EXISTS montymi_logouts_seen (token_id text PRIMARY KEY, seen_at bigint NOT NULL);
CREATE TABLE IF NOT EXISTS montymi_settings (name text PRIMARY KEY, value text NOT NULL);
`

/** What PostgresSessions needs of a database: node-postgres's Pool (or Client) fits as it is. */
export interface Queryable {
	// biome-ignore lint: rows are whatever the schema says
	query(text: string, values?: unknown[]): Promise<{ rows: any[]; rowCount?: number | null }>
}

export class PostgresSessions implements SessionStore {
	private ready: Promise<void> | null = null
	private pool: Queryable
	constructor(pool: Queryable) {
		this.pool = pool
	}

	private async q(text: string, values: unknown[] = []) {
		this.ready ??= this.pool.query(SCHEMA).then(() => undefined)
		await this.ready
		return this.pool.query(text, values)
	}

	async create(h: string, s: Session) {
		await this.q(
			'INSERT INTO montymi_sessions (token_hash, subject, sid, roles, refresh_token, checked_at, expires_at) VALUES ($1,$2,$3,$4,$5,$6,$7)',
			[
				h,
				s.subject,
				s.sessionId,
				s.roles.join(','),
				s.refreshToken,
				s.checkedAt,
				s.expiresAt,
			],
		)
	}
	async find(h: string) {
		const r = await this.q(
			'SELECT * FROM montymi_sessions WHERE token_hash = $1',
			[h],
		)
		const row = r.rows[0]
		if (!row) return null
		return {
			subject: row.subject,
			roles: (row.roles ? row.roles.split(',') : []) as Role[],
			sessionId: row.sid,
			refreshToken: row.refresh_token,
			checkedAt: Number(row.checked_at),
			expiresAt: Number(row.expires_at),
		}
	}
	async renewed(h: string, previous: string | null, i: Identity, now: number) {
		// Compare-and-swap on the refresh token: the auth service rotates it, so of two
		// concurrent renewals only one may store its result.
		const r = await this.q(
			'UPDATE montymi_sessions SET roles = $3, refresh_token = $4, checked_at = $5 WHERE token_hash = $1 AND refresh_token IS NOT DISTINCT FROM $2',
			[h, previous, i.roles.join(','), i.refreshToken, now],
		)
		return (r.rowCount ?? 0) > 0
	}
	async end(h: string) {
		await this.q('DELETE FROM montymi_sessions WHERE token_hash = $1', [h])
	}
	async endSession(sid: string) {
		return (
			(await this.q('DELETE FROM montymi_sessions WHERE sid = $1', [sid]))
				.rowCount ?? 0
		)
	}
	async endSubject(sub: string) {
		return (
			(await this.q('DELETE FROM montymi_sessions WHERE subject = $1', [sub]))
				.rowCount ?? 0
		)
	}
	async firstSighting(id: string, now: number) {
		await this.q('DELETE FROM montymi_logouts_seen WHERE seen_at < $1', [
			now - 3600,
		])
		const r = await this.q(
			'INSERT INTO montymi_logouts_seen (token_id, seen_at) VALUES ($1, $2) ON CONFLICT DO NOTHING',
			[id, now],
		)
		return (r.rowCount ?? 0) > 0
	}

	async pinApp(id: string) {
		await this.q(
			"INSERT INTO montymi_settings (name, value) VALUES ('app_id', $1) ON CONFLICT DO NOTHING",
			[id],
		)
		const r = await this.q(
			"SELECT value FROM montymi_settings WHERE name = 'app_id'",
		)
		return String(r.rows[0]?.value ?? '')
	}

	async stateSecret() {
		await this.q(
			"INSERT INTO montymi_settings (name, value) VALUES ('state_secret', $1) ON CONFLICT DO NOTHING",
			[randomBytes(32).toString('hex')],
		)
		// The kept one, whoever made it (never the one made here if another start won).
		const r = await this.q(
			"SELECT value FROM montymi_settings WHERE name = 'state_secret'",
		)
		const hex = r.rows[0]?.value
		if (typeof hex !== 'string' || !/^[0-9a-f]{64}$/.test(hex))
			throw new Error('the kept state secret is unreadable')
		return Buffer.from(hex, 'hex')
	}
}
