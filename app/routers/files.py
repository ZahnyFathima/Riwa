import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import ratelimit
from app.auth.deps import get_current_user
from app.config import get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import User
from app.services import uploads as svc

router = APIRouter(tags=["files"])


class UploadOut(BaseModel):
    id: uuid.UUID
    url: str
    kind: str
    content_type: str
    size_bytes: int


@router.post("/api/v1/uploads", response_model=UploadOut, status_code=201)
async def upload_file(
    kind: Literal["image", "private_doc"] = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Upload an image (public) or a private document (proof of enrolment). Max 5 MB."""
    ratelimit.enforce(f"upload:{user.id}", 30, 3600)
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(413, "FILE_TOO_LARGE", max_mb=limit // (1024 * 1024))
    upload = svc.save_upload(db, user, kind, data)
    return UploadOut(id=upload.id, url=svc.public_url(upload), kind=upload.kind,
                     content_type=upload.content_type, size_bytes=upload.size_bytes)


@router.get("/uploads/{stored_name}", include_in_schema=False)
def public_image(stored_name: str, db: Session = Depends(get_db)):
    upload = svc.find_public_image(db, stored_name)
    return FileResponse(svc.path_for(upload), media_type=upload.content_type,
                        headers={"Cache-Control": "public, max-age=86400"})


@router.get("/api/v1/files/{upload_id}")
def private_file(upload_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Private documents: only the owner and organisers can download them."""
    upload = svc.private_file_for(db, user, upload_id)
    return FileResponse(
        svc.path_for(upload),
        media_type=upload.content_type,
        filename=upload.stored_name,
        headers={"Cache-Control": "private, no-store"},
    )
