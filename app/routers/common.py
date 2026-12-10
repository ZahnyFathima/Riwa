"""Router-side helpers: pagination params, CSV responses."""

import csv
import io
from dataclasses import dataclass
from typing import Any

from fastapi import Query
from fastapi.responses import Response


@dataclass
class PageParams:
    page: int = Query(1, ge=1, le=100_000)
    page_size: int = Query(20, ge=1, le=100)


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> str:
    s = "" if value is None else str(value)
    # Neutralise spreadsheet formula injection (business names etc. are user-supplied).
    if s.startswith(_FORMULA_PREFIXES):
        s = "'" + s
    return s


def csv_response(sections: dict[str, Any], filename: str) -> Response:
    """Flattens a dashboard result: scalars into a metric/value block, lists of dicts into tables."""
    buf = io.StringIO()
    w = csv.writer(buf)
    scalars = {k: v for k, v in sections.items() if not isinstance(v, list | dict)}
    if scalars:
        w.writerow(["metric", "value"])
        for k, v in scalars.items():
            w.writerow([_cell(k), _cell(v)])
        w.writerow([])
    for name, value in sections.items():
        if isinstance(value, dict):
            w.writerow([_cell(name)])
            w.writerow(["key", "value"])
            for k, v in value.items():
                w.writerow([_cell(k), _cell(v)])
            w.writerow([])
        elif isinstance(value, list):
            w.writerow([_cell(name)])
            if value:
                headers = list(value[0].keys())
                w.writerow(headers)
                for row in value:
                    w.writerow([_cell(row.get(h)) for h in headers])
            w.writerow([])
    safe = "".join(c for c in filename if c.isalnum() or c in "-_") or "export"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe}.csv"'},
    )
