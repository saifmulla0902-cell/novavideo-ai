from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx

from app.core.config import Settings


class StorageError(Exception):
    """Raised when private Supabase Storage operations fail."""


class StorageCapExceededError(StorageError):
    """Raised when uploading a media asset would exceed the user's storage quota."""


class StorageService(ABC):
    """Abstraction over private object storage with signed download URLs."""

    @property
    @abstractmethod
    def bucket_name(self) -> str: ...

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def upload_bytes(self, object_path: str, content: bytes, content_type: str) -> str: ...

    @abstractmethod
    def create_signed_url(
        self,
        object_path: str,
        *,
        expires_in: int = 3600,
        download_filename: str | None = None,
    ) -> tuple[str, datetime]: ...

    def create_signed_urls_batch(
        self,
        object_paths: list[str],
        *,
        expires_in: int = 3600,
    ) -> dict[str, str]:
        urls: dict[str, str] = {}
        for path in object_paths:
            signed_url, _ = self.create_signed_url(path, expires_in=expires_in)
            urls[path] = signed_url
        return urls

    @abstractmethod
    def delete_object(self, object_path: str) -> None: ...


class SupabaseStorageService(StorageService):
    """Private Supabase Storage bucket client using backend-only service/secret credentials."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._supabase_url = (settings.effective_supabase_url or "").rstrip("/")
        self._secret_key = (settings.effective_supabase_secret_key or "").strip()
        self._bucket = settings.SUPABASE_STORAGE_BUCKET.strip()
        self._client = http_client

    @property
    def bucket_name(self) -> str:
        return self._bucket

    def is_configured(self) -> bool:
        return bool(self._supabase_url and self._secret_key and self._bucket)

    def _auth_headers(self) -> dict[str, str]:
        if not self.is_configured():
            raise StorageError("Private cloud storage is not configured on the backend.")
        headers = {
            "apikey": self._secret_key,
            "User-Agent": "novavideo-ai-backend/1.0",
        }
        # New Supabase sb_secret_ keys are not JWTs; passing them as Bearer triggers JWS parse errors.
        if not self._secret_key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {self._secret_key}"
        return headers

    def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        content: bytes | None = None,
        json_body: dict | None = None,
        timeout: float = 30.0,
    ) -> httpx.Response:
        try:
            if self._client is not None:
                return self._client.request(
                    method,
                    url,
                    headers=headers,
                    content=content,
                    json=json_body,
                    timeout=timeout,
                )
            with httpx.Client(timeout=timeout) as client:
                return client.request(
                    method,
                    url,
                    headers=headers,
                    content=content,
                    json=json_body,
                )
        except httpx.HTTPError as exc:
            raise StorageError("Network error while communicating with Supabase Storage.") from exc

    @staticmethod
    def _clean_object_path(object_path: str) -> str:
        cleaned = object_path.strip().lstrip("/")
        if not cleaned or ".." in cleaned.split("/"):
            raise StorageError("Invalid storage object path.")
        return quote(cleaned, safe="/")

    def _resolve_signed_url(self, raw_url: str, download_filename: str | None = None) -> str:
        if raw_url.startswith(("http://", "https://")):
            full_url = raw_url
        elif raw_url.startswith("/storage/v1/"):
            full_url = f"{self._supabase_url}{raw_url}"
        elif raw_url.startswith("/"):
            full_url = f"{self._supabase_url}/storage/v1{raw_url}"
        else:
            full_url = f"{self._supabase_url}/storage/v1/{raw_url}"

        if download_filename:
            sep = "&" if "?" in full_url else "?"
            full_url = f"{full_url}{sep}download={quote(download_filename)}"
        return full_url

    def upload_bytes(self, object_path: str, content: bytes, content_type: str) -> str:
        safe_path = self._clean_object_path(object_path)
        url = f"{self._supabase_url}/storage/v1/object/{quote(self._bucket)}/{safe_path}"
        headers = {
            **self._auth_headers(),
            "Content-Type": content_type,
            "x-upsert": "true",
        }
        response = self._request("POST", url, headers=headers, content=content, timeout=45.0)
        if response.status_code not in (200, 201):
            detail = _extract_storage_error(response)
            raise StorageError(f"Failed to save generated media to cloud storage: {detail}")
        return object_path.strip().lstrip("/")

    def create_signed_url(
        self,
        object_path: str,
        *,
        expires_in: int = 3600,
        download_filename: str | None = None,
    ) -> tuple[str, datetime]:
        safe_path = self._clean_object_path(object_path)
        url = f"{self._supabase_url}/storage/v1/object/sign/{quote(self._bucket)}/{safe_path}"
        headers = {
            **self._auth_headers(),
            "Content-Type": "application/json",
        }
        response = self._request(
            "POST",
            url,
            headers=headers,
            json_body={"expiresIn": expires_in},
            timeout=20.0,
        )
        if response.status_code != 200:
            detail = _extract_storage_error(response)
            raise StorageError(f"Failed to sign media download URL: {detail}")

        try:
            body = response.json()
        except ValueError as exc:
            raise StorageError("Invalid response when signing Supabase Storage URL.") from exc

        raw_signed = body.get("signedURL") or body.get("signedUrl")
        if not isinstance(raw_signed, str) or not raw_signed:
            raise StorageError("Supabase Storage did not return a signedURL.")

        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        return self._resolve_signed_url(raw_signed, download_filename=download_filename), expires_at

    def create_signed_urls_batch(
        self,
        object_paths: list[str],
        *,
        expires_in: int = 3600,
    ) -> dict[str, str]:
        if not object_paths:
            return {}
        if len(object_paths) == 1:
            url, _ = self.create_signed_url(object_paths[0], expires_in=expires_in)
            return {object_paths[0]: url}

        url = f"{self._supabase_url}/storage/v1/object/sign/{quote(self._bucket)}"
        headers = {
            **self._auth_headers(),
            "Content-Type": "application/json",
        }
        response = self._request(
            "POST",
            url,
            headers=headers,
            json_body={"expiresIn": expires_in, "paths": object_paths},
            timeout=25.0,
        )
        if response.status_code == 200:
            try:
                rows = response.json()
            except ValueError:
                rows = None
            if isinstance(rows, list):
                urls: dict[str, str] = {}
                for row in rows:
                    if isinstance(row, dict):
                        path = row.get("path")
                        signed = row.get("signedURL") or row.get("signedUrl")
                        if isinstance(path, str) and isinstance(signed, str) and signed:
                            urls[path] = self._resolve_signed_url(signed)
                if len(urls) == len(object_paths):
                    return urls

        # Safe individual fallback
        return super().create_signed_urls_batch(object_paths, expires_in=expires_in)

    def delete_object(self, object_path: str) -> None:
        safe_path = self._clean_object_path(object_path)
        url = f"{self._supabase_url}/storage/v1/object/{quote(self._bucket)}/{safe_path}"
        response = self._request("DELETE", url, headers=self._auth_headers(), timeout=20.0)
        if response.status_code in (200, 204, 404):
            return
        detail = _extract_storage_error(response)
        raise StorageError(f"Failed to delete media from cloud storage: {detail}")


def _extract_storage_error(response: httpx.Response) -> str:
    try:
        data = response.json()
        if isinstance(data, dict):
            return str(data.get("message") or data.get("error") or data)
    except ValueError:
        pass
    text = (response.text or "").strip()
    return text[:200] if text else f"HTTP {response.status_code}"
