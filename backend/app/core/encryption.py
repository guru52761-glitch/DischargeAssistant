"""Envelope encryption for PHI files and columns (AES-256-GCM, per-file data key).

Format written to storage:  DAENC1 || wrap_nonce(12) || wrapped_key(48) || data_nonce(12) || ciphertext
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings

MAGIC = b"DAENC1"
CTX = b"discharge-assistant-envelope-v1"


def _master_key(context: bytes = CTX) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"da-static-salt", info=context).derive(
        settings.encryption_key_bytes()
    )


def encrypt_bytes(data: bytes, context: bytes = CTX) -> bytes:
    aes = AESGCM(_master_key(context))
    data_key = AESGCM.generate_key(bit_length=256)
    wrap_nonce = os.urandom(12)
    wrapped = aes.encrypt(wrap_nonce, data_key, context)
    data_nonce = os.urandom(12)
    ciphertext = AESGCM(data_key).encrypt(data_nonce, data, context)
    return MAGIC + wrap_nonce + wrapped + data_nonce + ciphertext


def decrypt_bytes(blob: bytes, context: bytes = CTX) -> bytes:
    if not blob.startswith(MAGIC):
        raise ValueError("not an encrypted blob")
    body = blob[len(MAGIC) :]
    wrap_nonce, rest = body[:12], body[12:]
    wrapped, rest = rest[:48], rest[48:]
    data_nonce, ciphertext = rest[:12], rest[12:]
    data_key = AESGCM(_master_key(context)).decrypt(wrap_nonce, wrapped, context)
    return AESGCM(data_key).decrypt(data_nonce, ciphertext, context)


def encrypt_bytes_to_string(data: bytes, context: bytes = CTX) -> str:
    return base64.b64encode(encrypt_bytes(data, context)).decode()


def decrypt_string_to_bytes(value: str, context: bytes = CTX) -> bytes:
    return decrypt_bytes(base64.b64decode(value), context)
