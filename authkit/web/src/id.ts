/**
 * An app's id on the montymi network, and how to make one from text: the one rule in this app
 * (charon docs/contracts/registry.md). No Node imports, so the page and scripts use it too.
 */
export const APP_ID = /^[a-z][a-z0-9-]{1,30}$/

/** Lowercase letters, digits and `-` from any text: accents dropped, anything else a `-`. */
export function slug(text: string, max: number): string {
	return text
		.normalize('NFKD')
		.replace(/\p{M}/gu, '')
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, '-')
		.replace(/^-+|-+$/g, '')
		.slice(0, max)
		.replace(/-+$/, '')
}

/** An app id made from `text` (a site or repository name), or '' when none fits the rule. */
export function appIdFrom(text: string): string {
	const id = slug(text, 40)
		.replace(/^[^a-z]+/, '')
		.slice(0, 31)
		.replace(/-+$/, '')
	return APP_ID.test(id) ? id : ''
}
