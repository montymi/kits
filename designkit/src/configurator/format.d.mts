import type { DesignTokens } from "./types";
export class TokenValidationError extends Error {
  constructor(message: string);
}
export function validateTokens(value: unknown): DesignTokens;
export function generateTokenCss(input: DesignTokens): string;
