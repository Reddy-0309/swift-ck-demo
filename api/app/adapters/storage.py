"""Object storage behind one protocol. Browsers upload straight to it; the API holds no bytes."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import boto3
from boto3.exceptions import S3UploadFailedError
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import StorageSettings, get_settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


INLINE = frozenset(
    {
        "image/png", "image/jpeg", "image/webp",
        "audio/mpeg", "audio/wav", "audio/mp4", "audio/ogg", "video/mp2t",
    }
)  # fmt: skip


class StorageError(RuntimeError):
    """The storage service refused or could not be reached. Jobs retry it."""


class StorageBackend(Protocol):
    def start_multipart(self, key: str) -> str: ...
    def presign_part(self, key: str, multipart_id: str, number: int) -> str: ...
    def finish_multipart(self, key: str, multipart_id: str, etags: list[str]) -> None: ...
    def abort_multipart(self, key: str, multipart_id: str) -> None: ...
    def size(self, key: str) -> int | None: ...
    def read(self, key: str, start: int = 0, end: int | None = None) -> Iterator[bytes]: ...
    def save(self, key: str, target: Path) -> None: ...
    def put_files(self, files: Iterable[tuple[str, Path, str]]) -> None: ...
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def move(self, source: str, target: str, content_type: str) -> None: ...
    def delete(self, key: str) -> None: ...
    def keys(self, prefix: str) -> list[str]: ...
    def used(self, prefix: str) -> int: ...
    def presign_download(self, key: str, filename: str) -> str: ...
    def presign_view(self, key: str, content_type: str, ttl: int | None = None) -> str: ...
    def ready(self) -> bool: ...


class S3Storage:
    def __init__(self, bucket: str, settings: StorageSettings | None = None) -> None:
        s = settings or get_settings()
        self.bucket = bucket
        self.ttl = s.presign_ttl_seconds
        self.client = self._client(s, s.s3_endpoint)
        # Signatures cover the host name, so browser links are signed for the public address.
        self.public = self._client(s, s.s3_public_endpoint or s.s3_endpoint)

    @staticmethod
    def _client(s: StorageSettings, endpoint: str) -> S3Client:
        client: S3Client = boto3.client(
            "s3",
            endpoint_url=endpoint or None,
            region_name=s.s3_region,
            aws_access_key_id=s.s3_access_key.get_secret_value() or None,
            aws_secret_access_key=s.s3_secret_key.get_secret_value() or None,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path" if endpoint else "auto"},
                connect_timeout=5,
                read_timeout=60,
                retries={"max_attempts": 3, "mode": "standard"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        return client

    def start_multipart(self, key: str) -> str:
        try:
            return self.client.create_multipart_upload(Bucket=self.bucket, Key=key)["UploadId"]
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not start the upload") from exc

    def presign_part(self, key: str, multipart_id: str, number: int) -> str:
        return self.public.generate_presigned_url(
            "upload_part",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "UploadId": multipart_id,
                "PartNumber": number,
            },
            ExpiresIn=self.ttl,
        )

    def finish_multipart(self, key: str, multipart_id: str, etags: list[str]) -> None:
        parts = [{"PartNumber": i, "ETag": e} for i, e in enumerate(etags, start=1)]
        try:
            self.client.complete_multipart_upload(
                Bucket=self.bucket,
                Key=key,
                UploadId=multipart_id,
                MultipartUpload={"Parts": parts},  # type: ignore[typeddict-item]
            )
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not finish the upload") from exc

    def abort_multipart(self, key: str, multipart_id: str) -> None:
        try:
            self.client.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=multipart_id)
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in ("NoSuchUpload", "404"):
                raise StorageError("could not cancel the upload") from exc

    def size(self, key: str) -> int | None:
        try:
            return self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        except ClientError as exc:
            if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return None
            raise StorageError("could not read the object") from exc

    def read(self, key: str, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        """The object, or the bytes from ``start`` to ``end`` with both included."""
        span = (
            {"Range": f"bytes={start}-{'' if end is None else end}"}
            if start or end is not None
            else {}
        )
        try:
            body = self.client.get_object(
                Bucket=self.bucket,
                Key=key,
                **span,  # type: ignore[arg-type]
            )["Body"]
            yield from body.iter_chunks(1024 * 1024)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not read the object") from exc

    def put(self, key: str, data: bytes, content_type: str) -> None:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not store the object") from exc

    def save(self, key: str, target: Path) -> None:
        """Copy an object to a local file without holding it in memory."""
        try:
            self.client.download_file(self.bucket, key, str(target))
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not read the object") from exc

    def put_files(self, files: Iterable[tuple[str, Path, str]]) -> None:
        """Key, local file and media type of each. Several at a time: packages hold thousands."""

        def one(item: tuple[str, Path, str]) -> None:
            key, path, content_type = item
            try:
                self.client.upload_file(
                    str(path), self.bucket, key, ExtraArgs={"ContentType": content_type}
                )
            except (ClientError, BotoCoreError, S3UploadFailedError) as exc:
                raise StorageError("could not store the object") from exc

        with ThreadPoolExecutor(8) as pool:
            for _ in pool.map(one, files):
                pass

    def move(self, source: str, target: str, content_type: str) -> None:
        try:
            # The managed copy splits objects above 5 GB, which a single copy request refuses.
            self.client.copy(
                {"Bucket": self.bucket, "Key": source},
                self.bucket,
                target,
                ExtraArgs={"ContentType": content_type, "MetadataDirective": "REPLACE"},
            )
            self.client.delete_object(Bucket=self.bucket, Key=source)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not move the object") from exc

    def delete(self, key: str) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not delete the object") from exc

    def used(self, prefix: str) -> int:
        """Bytes under a prefix, as the storage itself counts them."""
        return sum(size for _, size in self._listed(prefix))

    def keys(self, prefix: str) -> list[str]:
        return [key for key, _ in self._listed(prefix)]

    def _listed(self, prefix: str) -> list[tuple[str, int]]:
        try:
            pages = self.client.get_paginator("list_objects_v2").paginate(
                Bucket=self.bucket, Prefix=prefix
            )
            return [(i["Key"], i["Size"]) for page in pages for i in page.get("Contents", [])]
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not list the objects") from exc

    def presign_download(self, key: str, filename: str) -> str:
        safe = "".join(c if c.isascii() and (c.isalnum() or c in "._- ") else "_" for c in filename)
        return self.public.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{safe}"',
            },
            ExpiresIn=self.ttl,
        )

    def presign_view(self, key: str, content_type: str, ttl: int | None = None) -> str:
        """Shown in a page only if it is a picture or a recording. Anything else downloads."""
        inline = content_type in INLINE
        return self.public.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ResponseContentDisposition": "inline" if inline else "attachment",
                "ResponseContentType": content_type if inline else "application/octet-stream",
            },
            ExpiresIn=ttl or self.ttl,
        )

    def ready(self) -> bool:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except (ClientError, BotoCoreError):
            return False
        return True


@lru_cache
def private_storage() -> S3Storage:
    return S3Storage(get_settings().s3_bucket_private)


@lru_cache
def content_storage() -> S3Storage:
    return S3Storage(get_settings().s3_bucket_content)


@lru_cache
def audit_storage() -> S3Storage:
    return S3Storage(get_settings().s3_bucket_audit)
