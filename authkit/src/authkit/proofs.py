"""Opt-in experimental adapter. Existing OIDC and session paths never call this."""

from __future__ import annotations

from typing import TYPE_CHECKING

from authkit.errors import NotPermitted

if TYPE_CHECKING:
    from cryptokit import HybridProof, TrustedKeys


def verify_protected_proof(
    keys: TrustedKeys, purpose: str, payload: bytes, proof: HybridProof,
) -> None:
    """Verify evidence, not authorization. A missing CryptoKit denies this operation."""
    try:
        from cryptokit import VerificationError, verify_hybrid
    except ImportError:
        raise NotPermitted("protected proof verifier unavailable") from None
    try:
        verify_hybrid(keys, purpose, payload, proof)
    except VerificationError:
        raise NotPermitted("protected proof did not verify") from None
