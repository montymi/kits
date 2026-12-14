/**
 * Small, expiring, HMAC-signed values for cookies (authkit's `signed.py`). The sign-in cookie
 * carries the sign-in's state, nonce and PKCE verifier, so no table holds half-finished sign-ins.
 * Signed, not encrypted: the browser that holds it (HttpOnly) cannot change it, and it is useless
 * anywhere but at this app's callback.
 */
import { createHmac, timingSafeEqual } from 'node:crypto'

const mac = (secret: Buffer, purpose: string, body: string) =>
	createHmac('sha256', secret).update(`${purpose}\0${body}`).digest('base64url')

export function seal(
	secret: Buffer,
	purpose: string,
	data: Record<string, unknown>,
	ttlS: number,
	now = Date.now() / 1000,
): string {
	const body = Buffer.from(
		JSON.stringify({ d: data, exp: Math.floor(now) + ttlS }),
	).toString('base64url')
	return `${body}.${mac(secret, purpose, body)}`
}

/** What `seal` sealed for this purpose, or `null` when altered, for another purpose, or expired. */
export function unseal(
	secret: Buffer,
	purpose: string,
	value: string | undefined | null,
	now = Date.now() / 1000,
): Record<string, unknown> | null {
	if (!value || value.split('.').length !== 2) return null
	const [body, got] = value.split('.')
	const want = mac(secret, purpose, body)
	if (
		got.length !== want.length ||
		!timingSafeEqual(Buffer.from(got), Buffer.from(want))
	)
		return null
	try {
		const sealed = JSON.parse(Buffer.from(body, 'base64url').toString('utf8'))
		if (
			!sealed ||
			typeof sealed.d !== 'object' ||
			typeof sealed.exp !== 'number' ||
			sealed.exp < now
		)
			return null
		return sealed.d
	} catch {
		return null
	}
}
