"""Object storage behind one protocol. Browsers upload straight to it; the API holds no bytes."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from typing import TYPE_CHECKING, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


INLINE = frozenset(
    {
        "image/png", "image/jpeg", "image/webp",
        "audio/mpeg", "audio/wav", "audio/mp4", "audio/ogg",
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
    def read(self, key: str) -> Iterator[bytes]: ...
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def move(self, source: str, target: str, content_type: str) -> None: ...
    def delete(self, key: str) -> None: ...
    def presign_download(self, key: str, filename: str) -> str: ...
    def presign_view(self, key: str, content_type: str) -> str: ...
    def ready(self) -> bool: ...


class S3Storage:
    def __init__(self, bucket: str) -> None:
        s = get_settings()
        self.bucket = bucket
        self.ttl = s.presign_ttl_seconds
        self.client = self._client(s.s3_endpoint)
        # Signatures cover the host name, so browser links are signed for the public address.
        self.public = self._client(s.s3_public_endpoint or s.s3_endpoint)

    @staticmethod
    def _client(endpoint: str) -> S3Client:
        s = get_settings()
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

    def read(self, key: str) -> Iterator[bytes]:
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
            yield from body.iter_chunks(1024 * 1024)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not read the object") from exc

    def put(self, key: str, data: bytes, content_type: str) -> None:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError("could not store the object") from exc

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

    def presign_view(self, key: str, content_type: str) -> str:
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
            ExpiresIn=self.ttl,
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
def audit_storage() -> S3Storage:
    return S3Storage(get_settings().s3_bucket_audit)
