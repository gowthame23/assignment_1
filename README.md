# AI Web Summarizer

A full-stack app that takes a webpage URL, scrapes its main text, and uses AI to generate a short summary.

**Live demo:** _coming soon_

**Stack:** React + Vite + Tailwind CSS (frontend) · FastAPI + BeautifulSoup (backend) · Groq API with the open-weight `gpt-oss-120b` model (free AI)

## How it works

1. The user pastes a URL and clicks **Summarize**. The UI shows a **Loading...** state, which the user can cancel.
2. The frontend sends `POST /api/summarize` with `{ "url": "..." }` to the FastAPI backend.
3. The backend checks the URL, downloads the page asynchronously with `httpx`, and extracts the main text with BeautifulSoup + lxml.
4. The text goes to the free Groq API, which returns a short overview plus key points.
5. The summary is sent back and shown in a card with the page title, a link to the source and a copy button.

### Details

- **Text extraction:** removes scripts, styles, navigation, menus, hidden elements, site headers/footers and Wikipedia-style `[1]` citation marks. It keeps the `<article>` or `<main>` with the most text (including the article's own headline), drops tiny fragments and duplicate lines, detects the page's character encoding, and cuts the text at 12k characters on a line boundary.
- **Safety:** blocks localhost, private networks and cloud metadata IPs, including when a public URL *redirects* to one (redirects are followed manually and each hop is checked). Downloads are capped at 5 MB with timeouts. The page text is fenced off in the prompt so instructions inside a page can't hijack the AI.
- **Performance:** fully async backend, a shared connection to Groq, HTML parsing run off the event loop, and a 15-minute in-memory cache so repeating a URL returns instantly.
- **Polite scraping:** it first identifies itself as a bot (required by sites like Wikipedia) and only retries with a browser User-Agent if the site returns 403.

## Project structure

```
backend/
  main.py          FastAPI app and /api/summarize endpoint
  scraper.py       URL validation, fetching, and text extraction
  summarizer.py    Groq API call
  requirements.txt
  .env.example     Template for backend/.env (Groq API key)
  tests/           pytest suite
frontend/
  src/App.jsx      UI: input, button, loading state, summary display
  vite.config.js   Dev server, proxies /api to the backend
  .env.example     Template for VITE_API_URL (production only)
render.yaml        Render deployment settings for the backend
```

## Run it locally

**You need:** Python 3.11+, Node.js 20+, and a free Groq API key.

### 1. Get a free Groq API key
Sign up at <https://console.groq.com/keys> (no credit card needed), click **Create API Key**, and copy the key (it starts with `gsk_`).

### 2. Put the key in `backend/.env`
The `.env` file goes **inside the `backend/` folder**, next to `main.py`:

```
assignment_1/
├── backend/
│   ├── .env            <- create this file here
│   ├── .env.example    <- template to copy
│   └── main.py
└── frontend/
```

Copy the template and add your key:

```bash
cd backend
copy .env.example .env         # macOS/Linux: cp .env.example .env
```

Then open `backend/.env` and set:

```
GROQ_API_KEY=gsk_your_key_here
```

`.env` is listed in `.gitignore`, so the key is never committed.

### 3. Start the backend (terminal 1)
```bash
cd backend
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

The API is now at <http://127.0.0.1:8000>. Check <http://127.0.0.1:8000/api/health>; it should return `{"status":"ok"}`.

### 4. Start the frontend (terminal 2)
```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>, paste a URL and click **Summarize**. In development, Vite forwards `/api` requests to the backend on port 8000, so the frontend needs no `.env` file locally.

## Deployment

The backend runs on **Render** and the frontend on **Vercel** (both free tiers).

**Backend (Render):** create a *Web Service* from this repo. `render.yaml` holds the settings:
- Root directory: `backend`
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
- Environment variables:
  - `GROQ_API_KEY`: your key
  - `CORS_ORIGINS`: the Vercel URL, e.g. `https://your-app.vercel.app`

**Frontend (Vercel):** import this repo with these settings:
- Root directory: `frontend`
- Framework: Vite (detected automatically)
- Environment variable: `VITE_API_URL`, the Render URL, e.g. `https://your-api.onrender.com`

The free Render service sleeps when idle, so the first request after a while can take about a minute. The UI shows a note explaining this.

## API

`POST /api/summarize`

```json
// request
{ "url": "https://en.wikipedia.org/wiki/Web_scraping" }

// response 200
{
  "url": "https://en.wikipedia.org/wiki/Web_scraping",
  "title": "Web scraping - Wikipedia",
  "summary": "Overview...\n\n- point\n- point",
  "word_count": 1850
}
```

The response also has `"cached": true` when it came from the cache.

Errors return `{ "detail": "human-readable message" }`:

| Status | When |
|---|---|
| 400 | Invalid URL, unknown domain, or a private/local address |
| 415 | The URL isn't a webpage (image, PDF, ...) |
| 422 | Missing `url` field, or the page has no readable text (JavaScript-only) |
| 429 | Groq rate limit reached |
| 500 | Server misconfigured (missing or invalid API key) or an unexpected error |
| 502 | The website returned an error/blocked us, or the AI service failed |
| 504 | The website or AI service timed out |

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest            # 22 offline tests (websites and Groq are mocked)
pytest -m live    # real Wikipedia scrape + real Groq summary (needs GROQ_API_KEY)
```

The tests cover:
- **Text extraction:** noise and citation removal, choosing the main article, deduplication, truncation, JavaScript-only pages, character encoding.
- **URL validation:** normalizing URLs, rejecting malformed ones, blocking private and local IPs, unknown domains.
- **Fetching:** retry after 403, 404, non-HTML pages, timeouts, redirects to private IPs.
- **Groq client:** missing or invalid key, rate limit, request payload.
- **API endpoint:** success and cache, error status codes, unexpected errors.

## Notes

- Only plain HTML is scraped. Pages that build their content with JavaScript may return little or no text.
- Requests to localhost or private IP addresses are blocked.
- The API key stays on the backend in `.env`, which git ignores.
