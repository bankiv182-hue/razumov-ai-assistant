"""Symmetric encryption for stored integration credentials.

Key resolution order (write path uses the FIRST available, read path tries
all in order until one decrypts successfully):

1. ``CREDENTIALS_ENCRYPTION_KEY`` — preferred. Must be a valid Fernet key
   (urlsafe base64-encoded 32-byte secret). Generate with
   ``python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"``.
2. ``SESSION_SECRET``-derived (SHA256 → urlsafe base64). Legacy fallback for
   deployments that pre-date the key split. Hard-fails if SESSION_SECRET is
   the dev placeholder or too short.

Keeping both keys readable lets us migrate existing rows without forcing all
users to re-link Gmail/Calendar/Yandex/WhatsApp on the day we add the new
env var.
"""
import base64
import hashlib
import json
import os

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from config import SESSION_SECRET

_INSECURE_DEFAULTS = {
    "dev-secret-change-in-prod-please",
    "change-me", "secret", "",
}

_multi_cache: MultiFernet | None = None


def _legacy_fernet_from_session_secret() -> Fernet:
    if SESSION_SECRET in _INSECURE_DEFAULTS or len(SESSION_SECRET) < 24:
        raise RuntimeError(
            "SESSION_SECRET небезопасен или слишком короток (нужно ≥24 символов) "
            "и CREDENTIALS_ENCRYPTION_KEY не задан. Установите CREDENTIALS_ENCRYPTION_KEY "
            "(см. env.example) перед подключением Gmail/Yandex/Calendar/WhatsApp."
        )
    digest = hashlib.sha256(SESSION_SECRET.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _build_multi() -> MultiFernet:
    keys: list[Fernet] = []
    explicit = os.environ.get("CREDENTIALS_ENCRYPTION_KEY", "").strip()
    if explicit:
        try:
            keys.append(Fernet(explicit.encode("utf-8")))
        except Exception as exc:
            raise RuntimeError(
                "CREDENTIALS_ENCRYPTION_KEY задан, но не является валидным Fernet-ключом. "
                "Сгенерируйте его командой: "
                "python -c \"from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())\""
            ) from exc
    # Always include the legacy SESSION_SECRET-derived key as a read fallback
    # when SESSION_SECRET is strong enough. This lets us decrypt rows that
    # were written before CREDENTIALS_ENCRYPTION_KEY was introduced.
    try:
        keys.append(_legacy_fernet_from_session_secret())
    except RuntimeError:
        if not keys:
            raise
    return MultiFernet(keys)


def _get_multi() -> MultiFernet:
    global _multi_cache
    if _multi_cache is None:
        _multi_cache = _build_multi()
    return _multi_cache


def encrypt_json(data: dict) -> str:
    return _get_multi().encrypt(json.dumps(data).encode("utf-8")).decode("utf-8")


def decrypt_json(token: str) -> dict:
    return json.loads(_get_multi().decrypt(token.encode("utf-8")).decode("utf-8"))


def encrypt_str(s: str) -> str:
    return _get_multi().encrypt(s.encode("utf-8")).decode("utf-8")


def decrypt_str(token: str) -> str:
    return _get_multi().decrypt(token.encode("utf-8")).decode("utf-8")


__all__ = [
    "encrypt_json", "decrypt_json", "encrypt_str", "decrypt_str", "InvalidToken",
]
