from __future__ import annotations

import asyncio
import mimetypes
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import get_settings


@dataclass(slots=True)
class UploadedObject:
    bucket: str
    object_key: str
    local_path: str
    content_type: str | None
    public_url: str | None
    uploaded: bool


class ArtifactStorageService:
    def __init__(self) -> None:
        settings = get_settings()
        self.settings = settings
        r2_bucket = settings.r2_bucket.strip()
        self.bucket_artifacts = (r2_bucket or settings.r2_bucket_artifacts or "artifacts").strip()
        self.bucket_assets = (r2_bucket or settings.r2_bucket_assets or self.bucket_artifacts).strip()
        self.endpoint_url = (
            settings.r2_endpoint.strip()
            or settings.r2_api_default_value.strip()
            or (
                f"https://{settings.r2_account_id.strip()}.r2.cloudflarestorage.com"
                if settings.r2_account_id.strip()
                else ""
            )
        )
        self.public_base_url = settings.r2_public_base_url.strip().rstrip("/")
        self.access_key_id = settings.r2_access_key_id.strip()
        self.secret_access_key = settings.r2_secret_access_key.strip()
        self.enabled = bool(self.endpoint_url and self.access_key_id and self.secret_access_key)
        self._client = None
        if self.enabled:
            try:
                import boto3
            except ImportError as exc:  # pragma: no cover - dependency issue
                raise RuntimeError("boto3 is required for R2 uploads") from exc
            self._client = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=self.access_key_id,
                aws_secret_access_key=self.secret_access_key,
                region_name="auto",
            )

    def build_object_key(self, *, artifact_id: str, version_number: int, filename: str, prefix: str = "artifacts") -> str:
        clean_filename = filename.lstrip("/").replace("\\", "/")
        return f"{prefix}/{artifact_id}/v{version_number:03d}/{clean_filename}"

    def public_url_for(self, bucket: str, object_key: str) -> str | None:
        if self.public_base_url:
            return f"{self.public_base_url}/{object_key.lstrip('/')}"
        if self.enabled and self.endpoint_url:
            return f"{self.endpoint_url.rstrip('/')}/{bucket}/{object_key.lstrip('/')}"
        return None

    async def upload_file(
        self,
        *,
        local_path: Path,
        bucket: str,
        object_key: str,
        content_type: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> UploadedObject:
        metadata = metadata or {}
        content_type = content_type or mimetypes.guess_type(local_path.name)[0]
        if self.enabled:
            await asyncio.to_thread(
                self._upload_file_sync,
                local_path=local_path,
                bucket=bucket,
                object_key=object_key,
                content_type=content_type,
                metadata=metadata,
            )
        return UploadedObject(
            bucket=bucket,
            object_key=object_key,
            local_path=str(local_path),
            content_type=content_type,
            public_url=self.public_url_for(bucket, object_key),
            uploaded=self.enabled,
        )

    async def upload_bundle(
        self,
        *,
        bucket: str,
        items: list[dict[str, Any]],
    ) -> list[UploadedObject]:
        results: list[UploadedObject] = []
        for item in items:
            results.append(
                await self.upload_file(
                    local_path=Path(item["local_path"]),
                    bucket=bucket,
                    object_key=str(item["object_key"]),
                    content_type=item.get("content_type"),
                    metadata=item.get("metadata"),
                )
            )
        return results

    async def download_file(self, *, bucket: str, object_key: str, local_path: Path) -> Path:
        if self.enabled:
            await asyncio.to_thread(
                self._download_file_sync,
                bucket=bucket,
                object_key=object_key,
                local_path=local_path,
            )
        return local_path

    async def delete_objects(self, *, bucket: str, object_keys: list[str]) -> list[str]:
        keys = [key.strip().lstrip("/") for key in object_keys if isinstance(key, str) and key.strip()]
        keys = sorted(set(keys))
        if not keys:
            return []
        if self.enabled:
            await asyncio.to_thread(self._delete_objects_sync, bucket=bucket, object_keys=keys)
        return keys

    async def download_to_tempfile(self, *, bucket: str, object_key: str, suffix: str | None = None) -> Path:
        suffix = suffix or Path(object_key).suffix or ".bin"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_path = Path(temp_file.name)
        await self.download_file(bucket=bucket, object_key=object_key, local_path=temp_path)
        return temp_path

    def _upload_file_sync(
        self,
        *,
        local_path: Path,
        bucket: str,
        object_key: str,
        content_type: str | None,
        metadata: dict[str, str],
    ) -> None:
        if self._client is None:
            raise RuntimeError("R2 client is not initialized")
        extra_args: dict[str, Any] = {}
        if content_type:
            extra_args["ContentType"] = content_type
        if metadata:
            extra_args["Metadata"] = metadata
        if extra_args:
            self._client.upload_file(str(local_path), bucket, object_key, ExtraArgs=extra_args)
        else:
            self._client.upload_file(str(local_path), bucket, object_key)

    def _download_file_sync(self, *, bucket: str, object_key: str, local_path: Path) -> None:
        if self._client is None:
            raise RuntimeError("R2 client is not initialized")
        self._client.download_file(bucket, object_key, str(local_path))

    def _delete_objects_sync(self, *, bucket: str, object_keys: list[str]) -> None:
        if self._client is None:
            raise RuntimeError("R2 client is not initialized")
        if len(object_keys) == 1:
            self._client.delete_object(Bucket=bucket, Key=object_keys[0])
            return
        self._client.delete_objects(
            Bucket=bucket,
            Delete={"Objects": [{"Key": key} for key in object_keys], "Quiet": True},
        )


__all__ = ["ArtifactStorageService", "UploadedObject"]
