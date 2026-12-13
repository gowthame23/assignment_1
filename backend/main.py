"""FastAPI backend: POST /api/summarize scrapes a URL and returns an AI summary."""

import logging
import os
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).resolve().parent / ".env")  # works no matter where the server is started

from scraper import ScrapeError, normalize_url, scrape
from summarizer import SummarizeError, close_client, summarize

logger = logging.getLogger("summarizer")

CACHE_TTL_SECONDS = 15 * 60
CACHE_MAX_ENTRIES = 128


class SummaryCache:
    """Small in-memory LRU cache so the same URL isn't scraped and summarized twice in a row."""

    def __init__(self, ttl: float, max_entries: int):
        self.ttl, self.max_entries = ttl, max_entries
        self._data: OrderedDict[str, tuple[float, dict]] = OrderedDict()

    def get(self, key: str) -> dict | None:
        item = self._data.get(key)
        if item is None or time.monotonic() - item[0] > self.ttl:
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return item[1]

    def set(self, key: str, value: dict) -> None:
        self._data[key] = (time.monotonic(), value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()


cache = SummaryCache(CACHE_TTL_SECONDS, CACHE_MAX_ENTRIES)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await close_client()


app = FastAPI(title="AI Web Summarizer", lifespan=lifespan)

# Comma-separated list of frontend URLs allowed to call this API (set to the Vercel URL in production)
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip().rstrip("/") for origin in CORS_ORIGINS.split(",") if origin.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class SummarizeRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)


class SummarizeResponse(BaseModel):
    url: str
    title: str
    summary: str
    word_count: int
    cached: bool = False


@app.exception_handler(Exception)
async def unexpected_error(_: Request, exc: Exception):
    logger.exception("Unexpected error", exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Something unexpected went wrong. Please try again."})


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.post("/api/summarize", response_model=SummarizeResponse)
async def summarize_url(req: SummarizeRequest):
    try:
        key = normalize_url(req.url)
    except ScrapeError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    if cached := cache.get(key):
        return SummarizeResponse(**cached, cached=True)

    try:
        page = await scrape(key)
        summary = await summarize(page["title"], page["text"])
    except (ScrapeError, SummarizeError) as exc:
        logger.info("Failed for %s: %s", key, exc)
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    result = {
        "url": page["url"],
        "title": page["title"],
        "summary": summary,
        "word_count": len(page["text"].split()),
    }
    cache.set(key, result)
    return SummarizeResponse(**result)
