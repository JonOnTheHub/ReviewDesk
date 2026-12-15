from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from reviewdesk.adapters.base import ParseResult
from reviewdesk.adapters.csv_adapter import CsvAdapter
from reviewdesk.api.deps import get_db, require_api_key
from reviewdesk.config import Settings, get_settings
from reviewdesk.ingest import ingest_reviews

router = APIRouter(prefix="/v1")

Conn = psycopg.Connection[dict[str, Any]]


async def read_body_capped(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=413, detail="request body too large")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise HTTPException(status_code=413, detail="request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


def save(conn: Conn, hotel_slug: str, parsed: ParseResult) -> dict[str, Any]:
    row = conn.execute("SELECT id FROM hotels WHERE slug = %s", (hotel_slug,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="hotel not found")
    result = ingest_reviews(conn, row["id"], parsed.reviews)
    conn.commit()
    return {
        "inserted": result.inserted,
        "duplicates": result.duplicates,
        "errors": [{"row": e.row, "message": e.message} for e in parsed.errors],
    }


@router.post("/reviews/csv", dependencies=[Depends(require_api_key)])
async def upload_csv(
    request: Request,
    hotel: Annotated[str, Query(min_length=1, max_length=63)],
    settings: Annotated[Settings, Depends(get_settings)],
    conn: Annotated[Conn, Depends(get_db)],
    source: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,50}$")] = "csv",
) -> dict[str, Any]:
    data = await read_body_capped(request, settings.max_request_bytes)
    try:
        parsed = CsvAdapter(source=source).parse(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await run_in_threadpool(save, conn, hotel, parsed)
