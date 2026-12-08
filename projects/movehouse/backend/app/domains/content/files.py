"""Bounded binary upload to a private volume; never construct paths from client filenames."""

import hashlib
import os
from pathlib import Path
from uuid import UUID, uuid4
from fastapi import Request
from app.core.errors import ServiceError

MAX_FILE_BYTES = 10 * 1024 * 1024
MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


def storage_root() -> Path:
    return Path(os.getenv("MOVEHOUSE_UPLOAD_DIR", "/app/uploads")).resolve()


def file_path(file_id: UUID) -> Path:
    return storage_root() / file_id.hex


def matches_type(head: bytes, tail: bytes, content_type: str) -> bool:
    if content_type == "image/png":
        return head.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in tail
    if content_type == "image/jpeg":
        return head.startswith(b"\xff\xd8\xff") and tail.endswith(b"\xff\xd9")
    if content_type == "image/webp":
        return head.startswith(b"RIFF") and head[8:12] == b"WEBP"
    return head.startswith(b"%PDF-") and b"%%EOF" in tail


async def store_upload(request: Request, file_id: UUID, kind: str):
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    if content_type not in MIME_TYPES or (
        content_type == "application/pdf" and kind != "floorplan"
    ):
        raise ServiceError(
            415,
            "unsupported_file_type",
            "사진은 JPEG·PNG·WebP, 평면도는 해당 이미지 또는 PDF만 지원합니다.",
        )
    limit = 20 * 1024 * 1024 if kind == "floorplan" else MAX_FILE_BYTES
    length = request.headers.get("content-length")
    if length and (not length.isdigit() or int(length) > limit):
        raise ServiceError(
            413,
            "file_too_large",
            "사진은 10MiB, 평면도는 20MiB 이하만 업로드할 수 있습니다.",
        )
    root = storage_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = root / (file_id.hex + "." + uuid4().hex + ".tmp")
    size, head, tail, digest = 0, b"", b"", hashlib.sha256()
    try:
        with os.fdopen(
            os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as output:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise ServiceError(
                        413,
                        "file_too_large",
                        "사진은 10MiB, 평면도는 20MiB 이하만 업로드할 수 있습니다.",
                    )
                head = (head + chunk)[:16]
                tail = (tail + chunk)[-1024:]
                digest.update(chunk)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        if not size or not matches_type(head, tail, content_type):
            raise ServiceError(
                422,
                "invalid_file_content",
                "파일 내용과 지정한 MIME 형식이 일치하지 않습니다.",
            )
        os.replace(temporary, file_path(file_id))
        return size, content_type, digest.hexdigest()
    finally:
        temporary.unlink(missing_ok=True)
