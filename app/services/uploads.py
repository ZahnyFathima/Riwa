"""File uploads on the local upload volume.

- `image`: logos, covers, avatars, product images. Public at /uploads/{stored_name}.
- `private_doc`: proof of enrolment. Served only to the owner and organisers at
  /api/v1/files/{id}. Never public.

The type is detected from the file's bytes (not its name). Images are re-encoded with
Pillow, which drops EXIF metadata such as GPS location (important for minors' photos)."""

import io
import uuid
import warnings
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import ApiError, not_found
from app.models import Upload, User

Image.MAX_IMAGE_PIXELS = 40_000_000
MAX_DIMENSION = 4000

_SIGNATURES = (
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"%PDF-", "application/pdf", "pdf"),
)


def sniff(data: bytes) -> tuple[str, str] | None:
    for magic, ctype, ext in _SIGNATURES:
        if data.startswith(magic):
            return ctype, ext
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def _reencode(data: bytes, ctype: str) -> bytes:
    fmt = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[ctype]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                probe.verify()
            img = Image.open(io.BytesIO(data))
            if img.format != fmt:
                raise ApiError(422, "UNSUPPORTED_FILE")
            if max(img.size) > MAX_DIMENSION:
                img.thumbnail((MAX_DIMENSION, MAX_DIMENSION))
            if fmt == "JPEG" and img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            out = io.BytesIO()
            # A fresh save without exif=/pnginfo= drops all metadata.
            img.save(out, format=fmt, **({"quality": 88} if fmt in ("JPEG", "WEBP") else {}))
            return out.getvalue()
    except ApiError:
        raise
    except Exception:
        raise ApiError(422, "UNSUPPORTED_FILE") from None


def _dir(kind: str) -> Path:
    d = Path(get_settings().upload_dir) / ("public" if kind == "image" else "private")
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_upload(db: Session, user: User, kind: str, data: bytes) -> Upload:
    if kind not in ("image", "private_doc"):
        raise ApiError(422, "UNSUPPORTED_FILE")
    if len(data) == 0:
        raise ApiError(422, "UNSUPPORTED_FILE")
    if len(data) > get_settings().max_upload_bytes:
        raise ApiError(413, "FILE_TOO_LARGE", max_mb=get_settings().max_upload_bytes // (1024 * 1024))
    detected = sniff(data)
    if detected is None:
        raise ApiError(422, "UNSUPPORTED_FILE")
    ctype, ext = detected
    if ctype == "application/pdf":
        if kind != "private_doc":
            raise ApiError(422, "UNSUPPORTED_FILE")
    else:
        data = _reencode(data, ctype)

    stored_name = f"{uuid.uuid4().hex}.{ext}"
    path = _dir(kind) / stored_name
    path.write_bytes(data)
    upload = Upload(owner_user_id=user.id, kind=kind, stored_name=stored_name, content_type=ctype,
                    size_bytes=len(data))
    db.add(upload)
    db.commit()
    return upload


def public_url(upload: Upload) -> str:
    return f"/uploads/{upload.stored_name}" if upload.kind == "image" else f"/api/v1/files/{upload.id}"


def path_for(upload: Upload) -> Path:
    return _dir(upload.kind) / upload.stored_name


def find_public_image(db: Session, stored_name: str) -> Upload:
    upload = db.scalars(
        select(Upload).where(Upload.stored_name == stored_name, Upload.kind == "image")
    ).first()
    if upload is None or not path_for(upload).is_file():
        raise not_found("file")
    return upload


def private_file_for(db: Session, user: User, upload_id: uuid.UUID) -> Upload:
    upload = db.get(Upload, upload_id)
    # 404 (not 403) for files the caller may not see, so ids can't be probed.
    if upload is None or upload.kind != "private_doc":
        raise not_found("file")
    if user.role != "organiser" and upload.owner_user_id != user.id:
        raise not_found("file")
    if not path_for(upload).is_file():
        raise not_found("file")
    return upload


def assert_owned_image(db: Session, user: User, url: str | None) -> None:
    """Image URL fields must point at an image uploaded by this user."""
    if not url:
        return
    name = url.removeprefix("/uploads/")
    if not db.scalar(
        select(Upload.id).where(Upload.stored_name == name, Upload.kind == "image",
                                Upload.owner_user_id == user.id)
    ):
        raise ApiError(422, "INVALID_UPLOAD_REFERENCE")


def assert_owned_private_doc(db: Session, user: User, url: str | None) -> None:
    if not url:
        return
    prefix = "/api/v1/files/"
    try:
        upload_id = uuid.UUID(url.removeprefix(prefix)) if url.startswith(prefix) else None
    except ValueError:
        upload_id = None
    upload = db.get(Upload, upload_id) if upload_id else None
    if upload is None or upload.kind != "private_doc" or upload.owner_user_id != user.id:
        raise ApiError(422, "INVALID_UPLOAD_REFERENCE")
