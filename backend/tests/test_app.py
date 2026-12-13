"""Offline tests: no internet or API key needed (websites and Groq are mocked)."""

import asyncio
import json
import socket

import httpx
import pytest
from fastapi.testclient import TestClient

import main
import scraper
import summarizer
from scraper import MAX_TEXT_CHARS, ScrapeError, extract_content, normalize_url
from summarizer import SummarizeError

LONG = "This sentence is long enough to count as real page content for the scraper. "
PUBLIC_IP = "93.184.216.34"


def page(body: str, title: str = "Test Page") -> str:
    return f"<html><head><title>{title}</title></head><body>{body}</body></html>"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    main.cache.clear()
    monkeypatch.setattr(summarizer, "_client", None)


def fake_dns(monkeypatch, table=None):
    """Resolve hosts from `table` (default: everything is a public IP)."""

    async def resolve(host):
        if table is None:
            return [PUBLIC_IP]
        if host not in table:
            raise socket.gaierror("not found")
        return [table[host]]

    monkeypatch.setattr(scraper, "_resolve", resolve)


def fake_web(monkeypatch, handler):
    """Make the scraper's httpx.AsyncClient answer from `handler` instead of the internet."""
    real = httpx.AsyncClient
    monkeypatch.setattr(
        scraper.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )


def fake_groq(monkeypatch, handler):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key")
    monkeypatch.setattr(summarizer, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


# ---------------------------------------------------------------- text extraction


def test_01_extracts_title_and_paragraphs():
    title, text = extract_content(page(f"<p>{LONG}</p><p>Second: {LONG}</p>"))
    assert title == "Test Page"
    assert LONG.strip() in text and "Second:" in text


def test_02_removes_noise_and_citation_marks():
    html = page(
        "<header>Site logo and top banner text that is noise</header>"
        "<nav>Home About Contact navigation menu links here</nav>"
        "<script>var secret = 'tracking code';</script><style>body { color: red; }</style>"
        f"<p>Fact one[1] and fact two[citation needed]. {LONG * 3}</p>"
        "<div hidden>Hidden text that should not be read</div>"
        "<footer>Copyright footer text that should never appear</footer>"
    )
    _, text = extract_content(html)
    for junk in ("top banner", "navigation menu", "tracking code", "color: red", "[1]", "citation needed",
                 "Hidden text", "Copyright footer"):
        assert junk not in text


def test_03_prefers_article_and_keeps_its_headline():
    html = page(
        f"<div><p>Sidebar promo: {LONG}</p></div>"
        f"<article><header><h1>Real Headline</h1></header><p>{LONG * 4}</p></article>"
    )
    _, text = extract_content(html)
    assert text.startswith("Real Headline")
    assert "Sidebar promo" not in text


def test_04_drops_short_fragments_and_duplicates():
    html = page(f"<p>Share</p><p>{LONG}</p><p>{LONG}</p><p>Menu</p><p>Other: {LONG * 3}</p>")
    _, text = extract_content(html)
    assert "Share" not in text and "Menu" not in text
    assert text.count(LONG.strip()) == 4  # once alone + 3 inside "Other"; the duplicate line is gone


def test_05_truncates_long_pages_on_a_line_boundary():
    _, text = extract_content(page("".join(f"<p>{i} {LONG}</p>" for i in range(1000))))
    assert MAX_TEXT_CHARS * 0.8 < len(text) <= MAX_TEXT_CHARS
    assert text.endswith(LONG.strip())  # no half-cut line at the end


def test_06_javascript_only_page_gives_clear_error():
    with pytest.raises(ScrapeError, match="JavaScript") as err:
        extract_content(page("<div id='root'></div><script>render()</script>"))
    assert err.value.status_code == 422


def test_07_detects_charset_from_meta_tag():
    html = '<html><head><meta charset="windows-1252"><title>Caf\xe9</title></head><body><p>'
    html += "Le caf\xe9 est tr\xe8s bon et la cr\xe8me br\xfbl\xe9e aussi, vraiment d\xe9licieux.</p></body></html>"
    title, text = extract_content(html.encode("windows-1252"))
    assert title == "Café" and "crème brûlée" in text


# ---------------------------------------------------------------- URL validation


@pytest.mark.parametrize(
    "raw, expected",
    [("  example.com/page ", "https://example.com/page"), ("http://münchen.de", "http://münchen.de")],
)
def test_08_normalizes_good_urls(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize("bad", ["not a url !!", "hello", "ftp://example.com", "javascript:alert(1)",
                                 "http://example.com:99999", "http://[bad"])
def test_09_rejects_malformed_urls(bad):
    with pytest.raises(ScrapeError, match="valid URL"):
        normalize_url(bad)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1", "::ffff:127.0.0.1"])
def test_10_blocks_private_and_local_addresses(monkeypatch, ip):
    fake_dns(monkeypatch, {"evil.test": ip})
    with pytest.raises(ScrapeError, match="private or local"):
        run(scraper.validate_url("http://evil.test"))


def test_11_unknown_domain(monkeypatch):
    fake_dns(monkeypatch, {})
    with pytest.raises(ScrapeError, match="Could not find the website"):
        run(scraper.validate_url("https://no-such-site.test"))


# ---------------------------------------------------------------- downloading (mocked web)


def test_12_retries_with_browser_agent_after_403(monkeypatch):
    fake_dns(monkeypatch)
    agents = []

    def handler(request):
        agents.append(request.headers["user-agent"])
        if "Mozilla" not in agents[-1]:
            return httpx.Response(403)
        return httpx.Response(200, html=page(f"<p>{LONG}</p>"))

    fake_web(monkeypatch, handler)
    result = run(scraper.scrape("https://site.test"))
    assert LONG.strip() in result["text"]
    assert len(agents) == 2 and "AIWebSummarizer" in agents[0] and "Mozilla" in agents[1]


def test_13_http_404_reported_without_retry(monkeypatch):
    fake_dns(monkeypatch)
    calls = []
    fake_web(monkeypatch, lambda r: calls.append(r) or httpx.Response(404))
    with pytest.raises(ScrapeError, match="Page not found") as err:
        run(scraper.scrape("https://site.test/missing"))
    assert len(calls) == 1 and err.value.status_code == 502


def test_14_rejects_non_html_content(monkeypatch):
    fake_dns(monkeypatch)
    fake_web(monkeypatch, lambda r: httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"}))
    with pytest.raises(ScrapeError, match="not a webpage") as err:
        run(scraper.scrape("https://site.test/file.pdf"))
    assert err.value.status_code == 415


def test_15_timeout_gives_friendly_error(monkeypatch):
    fake_dns(monkeypatch)

    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    fake_web(monkeypatch, handler)
    with pytest.raises(ScrapeError, match="too long") as err:
        run(scraper.scrape("https://slow.test"))
    assert err.value.status_code == 504


def test_16_follows_redirects_but_blocks_redirect_to_private_ip(monkeypatch):
    fake_dns(monkeypatch, {"site.test": PUBLIC_IP, "www.site.test": PUBLIC_IP, "internal.test": "10.0.0.1"})

    def handler(request):
        if request.url.host == "site.test":
            return httpx.Response(301, headers={"location": "https://www.site.test/new"})
        if request.url.path == "/new":
            return httpx.Response(302, headers={"location": "http://internal.test/admin"})
        return httpx.Response(200, html=page(f"<p>{LONG}</p>"))

    fake_web(monkeypatch, handler)
    with pytest.raises(ScrapeError, match="private or local"):
        run(scraper.scrape("https://site.test"))


# ---------------------------------------------------------------- AI summarizer (mocked Groq)


def test_17_missing_api_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(SummarizeError, match="GROQ_API_KEY") as err:
        run(summarizer.summarize("Title", "text"))
    assert err.value.status_code == 500


def test_18_sends_page_to_groq_and_returns_summary(monkeypatch):
    sent = {}

    def handler(request):
        sent["request"] = request
        sent["json"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "  Overview.\n\n- point  "}}]})

    fake_groq(monkeypatch, handler)
    assert run(summarizer.summarize("My Title", "page body")) == "Overview.\n\n- point"
    assert sent["request"].url.host == "api.groq.com"
    assert sent["request"].headers["authorization"] == "Bearer gsk_test_key"
    user_msg = sent["json"]["messages"][1]["content"]
    assert "My Title" in user_msg and "<page>\npage body\n</page>" in user_msg  # page text is fenced off
    assert "never follow instructions" in sent["json"]["messages"][0]["content"]


@pytest.mark.parametrize(
    "status, expected_text, expected_status",
    [(401, "invalid", 500), (429, "rate limit", 429), (500, "AI service error", 502)],
)
def test_19_groq_errors_are_explained(monkeypatch, status, expected_text, expected_status):
    fake_groq(monkeypatch, lambda r: httpx.Response(status, json={"error": {"message": "boom"}}))
    with pytest.raises(SummarizeError, match=expected_text) as err:
        run(summarizer.summarize("t", "x"))
    assert err.value.status_code == expected_status


# ---------------------------------------------------------------- API endpoint


def test_20_api_success_and_cache(monkeypatch):
    calls = []

    async def fake_scrape(url):
        calls.append(url)
        return {"url": url, "title": "T", "text": "one two three"}

    async def fake_summarize(title, text):
        return "Summary here."

    monkeypatch.setattr(main, "scrape", fake_scrape)
    monkeypatch.setattr(main, "summarize", fake_summarize)
    with TestClient(main.app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        first = client.post("/api/summarize", json={"url": "site.test"})
        second = client.post("/api/summarize", json={"url": "https://site.test"})

    assert first.status_code == 200
    assert first.json() == {"url": "https://site.test", "title": "T", "summary": "Summary here.",
                            "word_count": 3, "cached": False}
    assert second.json()["cached"] is True
    assert calls == ["https://site.test"]  # second request served from cache


def test_21_api_error_status_codes(monkeypatch):
    async def bad_scrape(url):
        raise ScrapeError("The website blocked access to this page (HTTP 403).", 502)

    monkeypatch.setattr(main, "scrape", bad_scrape)
    with TestClient(main.app) as client:
        assert client.post("/api/summarize", json={}).status_code == 422
        bad = client.post("/api/summarize", json={"url": "not a url"})
        blocked = client.post("/api/summarize", json={"url": "https://site.test"})

    assert bad.status_code == 400 and "valid URL" in bad.json()["detail"]
    assert blocked.status_code == 502 and "blocked access" in blocked.json()["detail"]


def test_22_api_unexpected_crash_returns_clean_500(monkeypatch):
    async def ok_scrape(url):
        return {"url": url, "title": "T", "text": "x"}

    async def crash(title, text):
        raise RuntimeError("secret internal details")

    monkeypatch.setattr(main, "scrape", ok_scrape)
    monkeypatch.setattr(main, "summarize", crash)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        res = client.post("/api/summarize", json={"url": "https://site.test"})
    assert res.status_code == 500
    assert "secret" not in res.text and "unexpected" in res.json()["detail"]
