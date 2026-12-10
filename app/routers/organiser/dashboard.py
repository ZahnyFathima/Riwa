import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.routers.common import csv_response
from app.services import dashboard

router = APIRouter(prefix="/dashboard")


@router.get("/{section}")
def dashboard_section(
    section: Literal["overview", "festival", "returns", "orders", "youth", "heritage", "loop"],
    edition_id: uuid.UUID | None = None,
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
    format: Literal["json", "csv"] = "json",
    db: Session = Depends(get_db),
):
    """Defaults to the current festival edition. `?format=csv` downloads the same data."""
    scope = dashboard.resolve_scope(db, edition_id, from_, to)
    result = dashboard.SECTIONS[section](db, scope)
    if format == "csv":
        return csv_response(result, f"rawi-{section}")
    return result
