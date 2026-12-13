# AI Web Summarizer

Paste a link to any webpage. The app reads the page and uses AI to give you a short summary.

**Live app:** https://assignment-1-omega-olive.vercel.app

> **Note:** The backend runs on a free server that sleeps when no one uses it.
> The first summary can take up to 1 minute while it wakes up. After that it is fast.

---

## What it does

1. You paste a link and click **Summarize**.
2. The page shows **Loading...** while it works.
3. The backend opens the link and pulls out the main text of the page.
4. It sends that text to a free AI (Groq), which writes a short summary.
5. The summary appears on the screen: a short overview and a few key points.

---

## Tools used

| Part | Tools |
|---|---|
| Frontend (what you see) | React, Vite, Tailwind CSS |
| Backend (the server) | Python, FastAPI |
| Reading the webpage | httpx, BeautifulSoup |
| AI | Groq API (free), model `openai/gpt-oss-120b` |
| Hosting | Vercel (frontend), Render (backend) |

---

## Folders and files

```
assignment_1/
├── backend/
│   ├── main.py            The API. Gets the link, returns the summary.
│   ├── scraper.py         Opens the webpage and pulls out the main text.
│   ├── summarizer.py      Sends the text to the AI and gets the summary back.
│   ├── requirements.txt   Python packages to install.
│   ├── .env.example       Example of the .env file (no real key).
│   └── tests/             Tests for the backend.
├── frontend/
│   ├── src/App.jsx        The web page: input box, button, loading, summary.
│   └── vite.config.js     Sends /api calls to the backend when running locally.
├── render.yaml            Settings for hosting the backend on Render.
└── README.md
```

---

## How to run it on your computer

### What you need

- Python 3.11 or newer
- Node.js 20 or newer
- A free Groq API key

### Step 1: Get a free Groq API key

1. Go to https://console.groq.com/keys and sign in. No credit card is needed.
2. Click **Create API Key**.
3. Copy the key. It starts with `gsk_`.

### Step 2: Create the `.env` file

The `.env` file holds your API key. **It goes inside the `backend` folder**, next to `main.py`:

```
assignment_1/
└── backend/
    ├── .env          <-- create it here
    ├── .env.example
    └── main.py
```

Copy the example file:

```bash
cd backend
copy .env.example .env        # on Mac/Linux use: cp .env.example .env
```

Open `backend/.env` and put in your key:

```
GROQ_API_KEY=gsk_your_key_here
```

Git ignores `.env`, so your key is never uploaded to GitHub.

### Step 3: Start the backend (terminal 1)

```bash
cd backend
python -m venv venv
venv\Scripts\activate         # on Mac/Linux use: source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

To check it works, open http://127.0.0.1:8000/api/health. You should see `{"status":"ok"}`.

### Step 4: Start the frontend (terminal 2)

Open a second terminal. Keep the first one running.

```bash
cd frontend
npm install
npm run dev
```

Now open http://localhost:5173, paste a link and click **Summarize**.

You do not need a `.env` file in the frontend when running locally.

---

## How the API works

There is one main endpoint: `POST /api/summarize`.

**You send:**

```json
{ "url": "https://en.wikipedia.org/wiki/Web_scraping" }
```

**You get back:**

```json
{
  "url": "https://en.wikipedia.org/wiki/Web_scraping",
  "title": "Web scraping - Wikipedia",
  "summary": "A short overview...\n\n- key point\n- key point",
  "word_count": 1850,
  "cached": false
}
```

`cached` is `true` when the same link was summarized in the last 15 minutes. That answer comes back right away, without calling the AI again.

**If something goes wrong**, you get a simple message, like:

```json
{ "detail": "Please enter a valid URL, e.g. https://example.com" }
```

| Code | Meaning |
|---|---|
| 400 | The link is wrong, the site does not exist, or it is a private/local address |
| 415 | The link is not a webpage (for example, an image or a PDF) |
| 422 | The page has no text to read (often pages that need JavaScript) |
| 429 | Too many AI requests. Wait a bit and try again |
| 500 | Problem on the server (for example, a missing API key) |
| 502 | The website or the AI service gave an error |
| 504 | The website or the AI service took too long |

---

## Good things built in

**It reads pages well**
- It removes menus, ads, headers, footers, scripts and hidden text.
- It finds the main article on the page.
- It removes repeated lines and tiny bits like "Share" or "Menu".
- It handles pages in other languages and character sets.

**It is safe**
- It will not open private or local addresses (like `localhost`), even if a link redirects there.
- It only downloads up to 5 MB, and it stops if a site is too slow.
- Text from the webpage cannot give orders to the AI.
- The API key stays on the server. It is never sent to the browser.

**It is fast**
- The backend is async, so it can handle many users at the same time.
- Repeated links come back instantly from a 15-minute cache.
- The AI usually answers in 1–2 seconds.

**It is polite to websites**
- It tells websites it is a bot, as sites like Wikipedia ask.

---

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest            # 22 tests, no internet or API key needed
pytest -m live    # real tests: a real webpage and the real AI (needs the API key)
```

The tests check:
- reading text from pages
- checking links
- downloading pages
- AI errors
- API answers

---

## How it is deployed

**Backend on Render**
- Root folder: `backend`
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
- Settings (environment variables):
  - `GROQ_API_KEY`: your Groq key
  - `CORS_ORIGINS`: the Vercel link (this lets the frontend talk to the backend)

**Frontend on Vercel**
- Root folder: `frontend`
- Framework: Vite
- Setting: `VITE_API_URL`, the Render backend link

---

## Limits

- Pages that load their text with JavaScript may show "Couldn't find readable text."
- Some websites block bots, and those pages cannot be read.
- Only the first part of very long pages (about 12,000 characters) is summarized.
