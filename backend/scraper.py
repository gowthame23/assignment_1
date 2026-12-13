"""Fetch a webpage safely and extract its main readable text."""

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

MAX_HTML_BYTES = 5 * 1024 * 1024  # stop downloading after 5 MB
MAX_TEXT_CHARS = 12_000  # enough for a good summary, keeps the AI request small and fast
MAX_REDIRECTS = 5
TIMEOUT = httpx.Timeout(15.0, connect=10.0)

HEADERS = {
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Identify honestly as a bot first (some sites, e.g. Wikipedia, require this);
# if a site rejects that with 403, retry once with a regular browser user agent.
USER_AGENTS = [
    "AIWebSummarizer/1.0 (+https://example.com/bot) httpx",
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
]

# Tags that never hold the main content of a page
NOISE_TAGS = [
    "script", "style", "noscript", "template", "svg", "iframe", "canvas", "form",
    "nav", "aside", "button", "input", "select", "textarea", "dialog",
]
CONTENT_TAGS = ["h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre", "td"]

CITATION_RE = re.compile(r"\[(?:\d+|[a-z]|citation needed|edit)\]", re.IGNORECASE)
WHITESPACE_RE = re.compile(r"\s+")
HOSTNAME_RE = re.compile(r"[\w.\-]+|[0-9a-f:.]+", re.IGNORECASE)  # domain (incl. unicode) or IPv6

try:  # lxml is ~30% faster; fall back to the built-in parser if it isn't installed
    import lxml  # noqa: F401

    PARSER = "lxml"
except ImportError:
    PARSER = "html.parser"


class ScrapeError(Exception):
    """A page couldn't be fetched or had no usable text. status_code is the HTTP status for the API."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------- URL safety


def normalize_url(url: str) -> str:
    """Add a missing scheme and check the URL is well formed (no network access)."""
    url = url.strip()
    if not re.match(r"^[a-z][a-z0-9+.\-]*://", url, re.IGNORECASE):
        url = "https://" + url

    try:
        parsed = urlparse(url)
        scheme, host = parsed.scheme, parsed.hostname or ""
        _ = parsed.port  # raises ValueError for an invalid port
    except ValueError:  # e.g. "http://[bad" or "http://site.com:99999"
        scheme, host = "", ""

    looks_like_host = HOSTNAME_RE.fullmatch(host) and ("." in host or ":" in host or host == "localhost")
    if scheme not in ("http", "https") or not looks_like_host or any(c.isspace() for c in url):
        raise ScrapeError("Please enter a valid URL, e.g. https://example.com")
    return url


async def _resolve(hostname: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(hostname, None)
    return [info[4][0] for info in infos]


async def _ensure_public_host(url: str) -> None:
    """Block localhost, private networks and cloud metadata IPs (prevents SSRF)."""
    hostname = urlparse(url).hostname
    try:
        addresses = await _resolve(hostname)
    except (socket.gaierror, UnicodeError):
        raise ScrapeError(f"Could not find the website '{hostname}'. Check the URL.")

    for address in addresses:
        ip = ipaddress.ip_address(address.split("%", 1)[0])  # drop IPv6 zone id
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise ScrapeError("URLs pointing to private or local addresses are not allowed.")


async def validate_url(url: str) -> str:
    url = normalize_url(url)
    await _ensure_public_host(url)
    return url


# ---------------------------------------------------------------- downloading


async def _fetch_once(client: httpx.AsyncClient, url: str, user_agent: str):
    """Download one page, following redirects manually so every hop is checked.

    Returns (final_url, status, body, charset); body is None on an HTTP error status.
    """
    for _ in range(MAX_REDIRECTS + 1):
        request = client.build_request("GET", url, headers={"User-Agent": user_agent})
        resp = await client.send(request, stream=True)
        try:
            if resp.is_redirect:
                location = resp.headers.get("location", "")
                url = normalize_url(urljoin(url, location))
                await _ensure_public_host(url)
                continue

            if resp.status_code >= 400:
                return url, resp.status_code, None, None

            content_type = resp.headers.get("content-type", "").lower()
            if content_type and "html" not in content_type and not content_type.startswith("text/"):
                kind = content_type.split(";")[0]
                raise ScrapeError(f"This URL is not a webpage (it is {kind}).", 415)

            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body += chunk
                if len(body) >= MAX_HTML_BYTES:
                    break
            return url, resp.status_code, bytes(body), resp.charset_encoding
        finally:
            await resp.aclose()

    raise ScrapeError("The website redirected too many times.", 502)


async def fetch_page(url: str) -> tuple[str, bytes, str | None]:
    """Return (final_url, html_bytes, charset)."""
    status = None
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=TIMEOUT, follow_redirects=False) as client:
            for user_agent in USER_AGENTS:
                final_url, status, body, charset = await _fetch_once(client, url, user_agent)
                if body is not None:
                    return final_url, body, charset
                if status != 403:
                    break
    except httpx.TimeoutException:
        raise ScrapeError("The website took too long to respond.", 504)
    except httpx.RequestError as exc:
        raise ScrapeError(f"Could not connect to the website ({exc.__class__.__name__}).", 502)

    if status in (401, 403):
        raise ScrapeError(f"The website blocked access to this page (HTTP {status}).", 502)
    if status == 404:
        raise ScrapeError("Page not found (HTTP 404). Check the URL.", 502)
    raise ScrapeError(f"The website returned an error (HTTP {status}).", 502)


# ---------------------------------------------------------------- text extraction


def _clean(text: str) -> str:
    return WHITESPACE_RE.sub(" ", CITATION_RE.sub("", text)).strip()


def _main_container(soup: BeautifulSoup):
    """Pick the <article>/<main> with the most text, unless it's a small part of the page."""
    body = soup.body or soup
    candidates = soup.find_all(["article", "main"]) + soup.find_all(attrs={"role": "main"})
    if not candidates:
        return body
    best = max(candidates, key=lambda tag: len(tag.get_text(strip=True)))
    best_len = len(best.get_text(strip=True))
    if best_len >= min(1500, 0.3 * len(body.get_text(strip=True))):
        return best
    return body


def _truncate(text: str, limit: int = MAX_TEXT_CHARS) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind("\n", 0, limit)  # end on a full line when possible
    return text[: cut if cut > limit * 0.8 else limit]


def extract_content(html: bytes | str, charset: str | None = None) -> tuple[str, str]:
    """Return (title, main_text) from raw HTML."""
    soup = BeautifulSoup(html, PARSER, from_encoding=charset if isinstance(html, bytes) else None)

    og_title = soup.find("meta", property="og:title")
    title = _clean(soup.title.get_text()) if soup.title else ""
    if not title and og_title and og_title.get("content"):
        title = _clean(og_title["content"])

    for tag in soup(NOISE_TAGS):
        tag.decompose()
    for tag in soup.select(
        "[hidden], [aria-hidden=true], [role=navigation], [role=menu], [role=banner], [role=contentinfo], "
        "sup.reference, .mw-editsection, .vector-dropdown"
    ):
        tag.decompose()
    # Site-wide header/footer are noise, but an article's own <header> holds its headline
    for tag in soup(["header", "footer"]):
        if not tag.find_parent(["article", "main"]):
            tag.decompose()

    root = _main_container(soup)

    lines, seen = [], set()
    for el in root.find_all(CONTENT_TAGS):
        if el.find(CONTENT_TAGS):  # text is captured by the nested content tag instead
            continue
        line = _clean(el.get_text(" "))
        if len(line) < 25 and el.name[0] != "h":
            continue  # drop fragments like "Share", "Menu", "Read more"
        if line and line not in seen:
            seen.add(line)
            lines.append(line)

    text = "\n".join(lines)
    if len(text) < 200:  # little structured content; fall back to all visible text
        text = _clean(root.get_text(" "))

    if len(text) < 50:
        raise ScrapeError(
            "Couldn't find readable text on this page. It may need JavaScript to load its content.", 422
        )
    return title, _truncate(text)


async def scrape(url: str) -> dict:
    """Validate, download and extract a page. Returns {'url', 'title', 'text'}."""
    url = await validate_url(url)
    final_url, body, charset = await fetch_page(url)
    title, text = await asyncio.to_thread(extract_content, body, charset)  # CPU work off the event loop
    return {"url": final_url, "title": title, "text": text}
