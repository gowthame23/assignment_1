import { useEffect, useRef, useState } from "react";

const API_URL = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");
const REQUEST_TIMEOUT_MS = 90_000;
const SLOW_HINT_AFTER_MS = 8_000;

// Split the AI reply into an overview paragraph and bullet points
function parseSummary(text) {
  const overview = [];
  const points = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const bullet = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (bullet) points.push(bullet[1]);
    else overview.push(line);
  }
  return { overview: overview.join(" "), points };
}

async function requestSummary(url, signal) {
  const res = await fetch(`${API_URL}/api/summarize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
    signal,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    // FastAPI validation errors come back as a list
    const detail = Array.isArray(data.detail) ? "Please enter a valid URL." : data.detail;
    throw new Error(detail || `Request failed (HTTP ${res.status}).`);
  }
  return { ...data, parsed: parseSummary(data.summary) };
}

function Spinner() {
  return (
    <svg className="h-5 w-5 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
    </svg>
  );
}

function LoadingCard() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_HINT_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);

  return (
    <div className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm" role="status">
      <p className="mb-4 flex items-center gap-2 text-sm font-medium text-indigo-600">
        <Spinner /> Loading... scraping the page and generating a summary
      </p>
      {slow && (
        <p className="mb-4 text-sm text-slate-500">
          Taking a while? The free server may be waking up from sleep. The first request can take up to a minute.
        </p>
      )}
      <div className="animate-pulse space-y-3" aria-hidden="true">
        <div className="h-4 w-3/4 rounded bg-slate-200" />
        <div className="h-4 w-full rounded bg-slate-200" />
        <div className="h-4 w-5/6 rounded bg-slate-200" />
        <div className="h-4 w-2/3 rounded bg-slate-200" />
      </div>
    </div>
  );
}

function SummaryCard({ result }) {
  const [copied, setCopied] = useState(false);
  const { overview, points } = result.parsed;

  async function copySummary() {
    try {
      await navigator.clipboard.writeText(result.summary);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard is unavailable on insecure (non-https, non-localhost) pages; ignore quietly
    }
  }

  return (
    <article className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
      <div className="mb-5 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 className="text-xl font-semibold text-slate-900">{result.title || "Summary"}</h2>
          <a
            href={result.url}
            target="_blank"
            rel="noreferrer"
            className="block truncate text-sm text-indigo-600 hover:underline"
          >
            {result.url}
          </a>
        </div>
        <button
          type="button"
          onClick={copySummary}
          className="shrink-0 rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-600 transition hover:bg-slate-50"
        >
          {copied ? "Copied!" : "Copy"}
        </button>
      </div>

      {overview && <p className="leading-relaxed text-slate-700">{overview}</p>}

      {points.length > 0 && (
        <>
          <h3 className="mt-6 mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">
            Key points
          </h3>
          <ul className="space-y-2">
            {points.map((point, i) => (
              <li key={i} className="flex gap-3 text-slate-700">
                <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-500" aria-hidden="true" />
                <span>{point}</span>
              </li>
            ))}
          </ul>
        </>
      )}

      <p className="mt-6 border-t border-slate-100 pt-4 text-xs text-slate-400">
        Summarized from ~{result.word_count.toLocaleString()} words of page text · Powered by Groq
        {result.cached && " · cached result"}
      </p>
    </article>
  );
}

export default function App() {
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const controllerRef = useRef(null);

  async function handleSubmit(e) {
    e.preventDefault();
    const target = url.trim();
    if (!target || loading) return;

    const controller = new AbortController();
    controllerRef.current = controller;
    const timer = setTimeout(() => controller.abort("timeout"), REQUEST_TIMEOUT_MS);

    setLoading(true);
    setError("");
    setResult(null);

    try {
      setResult(await requestSummary(target, controller.signal));
    } catch (err) {
      if (controller.signal.aborted) {
        if (controller.signal.reason === "timeout") setError("The request took too long. Please try again.");
      } else if (err instanceof TypeError) {
        setError("Could not reach the server. Is the backend running?");
      } else {
        setError(err.message);
      }
    } finally {
      clearTimeout(timer);
      setLoading(false);
    }
  }

  function cancel() {
    controllerRef.current?.abort("cancelled");
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 via-indigo-50 to-sky-50 text-slate-800">
      <main className="mx-auto max-w-3xl px-4 py-16 sm:py-24">
        <header className="mb-10 text-center">
          <h1 className="text-4xl font-bold tracking-tight text-slate-900 sm:text-5xl">
            AI Web <span className="text-indigo-600">Summarizer</span>
          </h1>
          <p className="mt-3 text-slate-600">
            Paste any article or webpage link and get a short AI summary in seconds.
          </p>
        </header>

        <form onSubmit={handleSubmit} className="flex flex-col gap-3 sm:flex-row">
          <label htmlFor="url" className="sr-only">Webpage URL</label>
          <input
            id="url"
            type="text"
            inputMode="url"
            autoComplete="url"
            autoFocus
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://example.com/article"
            disabled={loading}
            className="flex-1 rounded-xl border border-slate-300 bg-white px-4 py-3 shadow-sm outline-none transition focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100 disabled:bg-slate-100"
          />
          {loading ? (
            <button
              type="button"
              onClick={cancel}
              className="flex items-center justify-center gap-2 rounded-xl bg-slate-700 px-6 py-3 font-semibold text-white shadow-sm transition hover:bg-slate-800"
            >
              <Spinner /> Loading... (cancel)
            </button>
          ) : (
            <button
              type="submit"
              disabled={!url.trim()}
              className="rounded-xl bg-indigo-600 px-6 py-3 font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-indigo-300"
            >
              Summarize
            </button>
          )}
        </form>

        <div aria-live="polite">
          {loading && <LoadingCard />}

          {error && (
            <div className="mt-8 rounded-2xl border border-red-200 bg-red-50 p-5 text-red-700" role="alert">
              <p className="font-semibold">Something went wrong</p>
              <p className="mt-1 text-sm">{error}</p>
            </div>
          )}

          {result && <SummaryCard key={result.url} result={result} />}
        </div>
      </main>
    </div>
  );
}
