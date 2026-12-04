"""BYOK encryption and configuration fingerprints."""

from __future__ import annotations

import hashlib
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from tool_dock.domain.ai import AiConfigError


class SecretBox:
    """Encrypt model keys at rest; the key file stays next to the local database."""

    def __init__(self, configured_key: str, data_dir: Path) -> None:
        key = configured_key.encode() if configured_key else b""
        if not key:
            path = data_dir / "secret.key"
            if path.exists():
                key = path.read_bytes().strip()
            else:
                key = Fernet.generate_key()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(key)
                try:
                    path.chmod(0o600)
                except OSError:
                    pass
        try:
            self._fernet = Fernet(key)
        except (ValueError, TypeError) as exc:
            raise AiConfigError("TOOL_DOCK_SECRET_KEY 不是有效的 Fernet Key") from exc

    def encrypt(self, value: str) -> str:
        if not value:
            return ""
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str:
        if not value:
            return ""
        try:
            return self._fernet.decrypt(value.encode()).decode()
        except (InvalidToken, ValueError) as exc:
            raise AiConfigError("保存的 Key 无法解密，请重新填写") from exc

    @staticmethod
    def hint(value: str) -> str:
        if not value:
            return ""
        if len(value) <= 8:
            return "••••"
        return f"{value[:3]}…{value[-4:]}"

    @staticmethod
    def fingerprint(base_url: str, model: str, encrypted_key: str) -> str:
        payload = f"{base_url.rstrip('/')}|{model}|{encrypted_key}".encode()
        return hashlib.sha256(payload).hexdigest()
