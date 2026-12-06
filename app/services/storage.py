from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from app.core.config import get_settings
from app.core.encryption import get_encryptor


class EncryptedFileStorage:
    """Local encrypted volume storage using AES-256-GCM envelope encryption."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or get_settings().document_storage_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.encryptor = get_encryptor()

    def save_encrypted(self, data: bytes, prefix: str = "doc") -> tuple[str, str]:
        """Encrypt and persist bytes; returns (storage_key, sha256)."""
        sha256 = hashlib.sha256(data).hexdigest()
        key = f"{prefix}/{uuid.uuid4().hex}.enc"
        dest = self.base_dir / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        ciphertext = self.encryptor.encrypt_bytes(data, aad=key.encode("utf-8"))
        dest.write_bytes(ciphertext)
        return key, sha256

    def read_decrypted(self, storage_key: str) -> bytes:
        """Read and decrypt bytes for storage_key."""
        src = (self.base_dir / storage_key).resolve()
        base_resolved = self.base_dir.resolve()
        if not str(src).startswith(str(base_resolved)):
            raise ValueError("Invalid storage key path")
        ciphertext = src.read_bytes()
        return self.encryptor.decrypt_bytes(ciphertext, aad=storage_key.encode("utf-8"))

    def delete_file(self, storage_key: str) -> None:
        """Delete an encrypted file if it exists."""
        src = (self.base_dir / storage_key).resolve()
        base_resolved = self.base_dir.resolve()
        if str(src).startswith(str(base_resolved)) and src.exists():
            src.unlink()


def get_storage() -> EncryptedFileStorage:
    """Return an EncryptedFileStorage instance."""
    return EncryptedFileStorage()
