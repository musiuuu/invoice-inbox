"""The approval page. Start it with: uvicorn inbox.app:app

It has no login. Keep it on your own machine or put it behind one.
"""

import io
import os
from functools import lru_cache
from pathlib import Path

import pypdfium2 as pdfium
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .read import PDF_LOCK
from .store import Store

app = FastAPI(title="Invoice inbox")


class Decision(BaseModel):
    approve: bool


@lru_cache
def get_store() -> Store:
    return Store(Path(os.environ.get("INBOX_WORK", "work")))


@app.get("/")
def home() -> FileResponse:
    return FileResponse(Path(__file__).with_name("page.html"))


@app.get("/waiting")
async def waiting() -> dict:
    store = get_store()
    documents = [{k: d[k] for k in ("hash", "file", "invoice", "problems")} for d in store.all("review")]
    return {
        "documents": documents,
        "passed": len(store.all("ready")),
        "approved": len(store.all("approved")),
        "rejected": len(store.all("rejected")),
    }


@app.get("/page/{digest}")
async def picture(digest: str) -> Response:
    """The first page as a picture, because phones don't show PDFs inside a page."""
    match = [d for d in get_store().all("review", "ready", "approved", "rejected") if d["hash"] == digest]
    if not match or not Path(match[0]["path"]).exists():
        raise HTTPException(404, "That file has moved or was never received.")
    image = io.BytesIO()
    with PDF_LOCK, pdfium.PdfDocument(match[0]["path"]) as document:
        document[0].render(scale=1.8).to_pil().save(image, "PNG")
    return Response(image.getvalue(), media_type="image/png")


@app.post("/decide/{digest}")
async def decide(digest: str, body: Decision) -> dict:
    if not get_store().decide(digest, body.approve):
        raise HTTPException(409, "Someone has already decided this one. Reload the page.")
    return {"saved": True}
