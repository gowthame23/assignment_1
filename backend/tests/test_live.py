"""Live tests: hit the real internet and the real Groq API.

Run with:  pytest -m live
The Groq test is skipped automatically until GROQ_API_KEY is set in backend/.env.
"""

import asyncio
import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

import main
from scraper import scrape

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

pytestmark = pytest.mark.live

has_key = os.getenv("GROQ_API_KEY", "your_groq_api_key_here") != "your_groq_api_key_here"


def test_live_scrape_wikipedia():
    page = asyncio.run(scrape("https://en.wikipedia.org/wiki/Web_scraping"))
    assert "Web scraping" in page["title"]
    assert len(page["text"]) > 2000


@pytest.mark.skipif(not has_key, reason="GROQ_API_KEY not set in backend/.env")
def test_live_full_summary_end_to_end():
    with TestClient(main.app) as client:
        res = client.post("/api/summarize", json={"url": "https://en.wikipedia.org/wiki/Web_scraping"})
    assert res.status_code == 200, res.text
    data = res.json()
    assert len(data["summary"]) > 100
    assert "- " in data["summary"]  # has bullet points
    print("\n--- AI SUMMARY ---\n" + data["summary"])
