from __future__ import annotations

import base64
import hashlib
import os
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings


def _normalize_key(raw_key: str) -> bytes:
    """Decode a 32-byte key from base64/urlsafe-base64 or derive via SHA-256."""
    try:
        decoded = base64.urlsafe_b64decode(raw_key.encode("ascii"))
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass
    return hashlib.sha256(raw_key.encode("utf-8")).digest()


class EnvelopeEncryptor:
    """AES-256-GCM envelope encryption for PHI fields and stored files."""

    def __init__(self, master_key: str) -> None:
        self._master_key = _normalize_key(master_key)
        self._master_aead = AESGCM(self._master_key)

    def encrypt_bytes(self, plaintext: bytes, aad: bytes = b"") -> bytes:
        """Encrypt arbitrary bytes with a fresh per-item 256-bit data key."""
        dek = os.urandom(32)
        wrap_nonce = os.urandom(12)
        wrapped_dek = self._master_aead.encrypt(wrap_nonce, dek, aad)

        data_nonce = os.urandom(12)
        ciphertext = AESGCM(dek).encrypt(data_nonce, plaintext, aad)
        # Format: 12B wrap_nonce | 2B wrapped_len | wrapped_dek | 12B data_nonce | ciphertext
        wrapped_len = len(wrapped_dek).to_bytes(2, "big")
        return wrap_nonce + wrapped_len + wrapped_dek + data_nonce + ciphertext

    def decrypt_bytes(self, blob: bytes, aad: bytes = b"") -> bytes:
        """Decrypt bytes produced by encrypt_bytes."""
        wrap_nonce = blob[:12]
        wrapped_len = int.from_bytes(blob[12:14], "big")
        offset = 14 + wrapped_len
        wrapped_dek = blob[14:offset]
        data_nonce = blob[offset : offset + 12]
        ciphertext = blob[offset + 12 :]

        dek = self._master_aead.decrypt(wrap_nonce, wrapped_dek, aad)
        return AESGCM(dek).decrypt(data_nonce, ciphertext, aad)

    def encrypt_text(self, plaintext: str | None) -> str | None:
        """Encrypt a UTF-8 string into a URL-safe base64 token."""
        if plaintext is None:
            return None
        encrypted = self.encrypt_bytes(plaintext.encode("utf-8"))
        return base64.urlsafe_b64encode(encrypted).decode("ascii")

    def decrypt_text(self, token: str | None) -> str | None:
        """Decrypt a string produced by encrypt_text."""
        if token is None:
            return None
        blob = base64.urlsafe_b64decode(token.encode("ascii"))
        return self.decrypt_bytes(blob).decode("utf-8")


@lru_cache(maxsize=1)
def get_encryptor() -> EnvelopeEncryptor:
    """Return a cached EnvelopeEncryptor using DATA_ENCRYPTION_KEY."""
    return EnvelopeEncryptor(get_settings().data_encryption_key)


def safe_decrypt_text(token: str | None, default: str = "") -> str:
    """Decrypt for display purposes; returns `default` instead of raising when the
    value cannot be decrypted (e.g. data written with a different key)."""
    try:
        return get_encryptor().decrypt_text(token) or default
    except Exception:
        return default
