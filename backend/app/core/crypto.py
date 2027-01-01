import base64
import binascii
import hashlib
import re

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings

_HF_TOKEN_PATTERN = re.compile(r"hf_[A-Za-z0-9_-]{8,}")


class BYOKCryptoError(Exception):
    """Base error for BYOK secret encryption/decryption."""


class BYOKNotConfiguredError(BYOKCryptoError):
    """Raised when BYOK_ENCRYPTION_KEY is missing or too short."""


class BYOKDecryptionError(BYOKCryptoError):
    """Raised when stored ciphertext cannot be decrypted with current key."""


def _build_fernet(settings: Settings) -> Fernet:
    raw = (settings.BYOK_ENCRYPTION_KEY or "").strip()
    if len(raw) < 16:
        raise BYOKNotConfiguredError(
            "Server token encryption (BYOK_ENCRYPTION_KEY) is not configured yet."
        )

    try:
        raw_bytes = raw.encode("ascii")
        decoded = base64.urlsafe_b64decode(raw_bytes)
        if len(decoded) == 32:
            return Fernet(raw_bytes)
    except (UnicodeEncodeError, binascii.Error, ValueError):
        pass

    derived_key = base64.urlsafe_b64encode(hashlib.sha256(raw.encode("utf-8")).digest())
    return Fernet(derived_key)


def encrypt_secret(plaintext: str, settings: Settings) -> str:
    """Encrypt a user provider secret using Fernet backed by BYOK_ENCRYPTION_KEY."""
    cleaned = plaintext.strip()
    if not cleaned:
        raise ValueError("Secret to encrypt must not be empty.")
    fernet = _build_fernet(settings)
    return fernet.encrypt(cleaned.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, settings: Settings) -> str:
    """Decrypt a stored user provider secret. Never logs plaintext or ciphertext."""
    fernet = _build_fernet(settings)
    try:
        plaintext_bytes = fernet.decrypt(ciphertext.encode("ascii"))
        return plaintext_bytes.decode("utf-8")
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError, ValueError, TypeError) as exc:
        raise BYOKDecryptionError(
            "Your saved Hugging Face token could not be decrypted. Please re-save or delete it in Settings."
        ) from exc


def redact_hf_tokens(text: str, extra_token: str | None = None) -> str:
    """Scrub any explicit or pattern-matched Hugging Face token from logs and error text."""
    cleaned = text or ""
    if extra_token and extra_token.strip():
        cleaned = cleaned.replace(extra_token.strip(), "[REDACTED]")
    return _HF_TOKEN_PATTERN.sub("[REDACTED_HF_TOKEN]", cleaned)
