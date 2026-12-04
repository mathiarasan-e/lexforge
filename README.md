# LexForge

**Regulatory Conflict Intelligence** — an evidence-first prototype that detects conflicts between cross-border data rules, proves each one with verbatim statutory text, proposes technical controls, and re-evaluates those controls when a regulation changes.

**Live demo:** <https://lexforgeapi-50048538312.development.catalystappsail.in>  
**Public repository:** <https://github.com/mathiarasan-e/lexforge>

Built for a 2-hour hackathon sprint. No database, no vector store, no agent framework: a Flask API, a curated JSON corpus, deterministic conflict logic, and an optional Groq narrative layer (Gemini is supported as a fallback).

---

## The demo scenario

> "Store Indian users' personal data in a US-based cloud server and allow our global audit team to access it."

LexForge returns:

- **6 findings** across India, the EU, Singapore and the US — including three high-severity conflicts.
- **Verbatim evidence** for each finding (DPDP Act s.16, GDPR Art. 48, 18 U.S.C. §2713, PDPA s.26, RBI payment-data directive, and more).
- **A conflict matrix** showing where each jurisdiction is exposed.
- **Five technical controls**, each linked to the findings it closes.
- **An amendment simulator** that injects a realistic change and shows which findings appear, resolve, or persist — and which recommendation is now insufficient.

Try the other seeded scenarios in the UI:

- Payments processed in Singapore for Indian customers.
- EU records hosted in Virginia with a US audit team.

---

## Why this is not a chatbot

| Risk with LLM-only legal tools | LexForge control |
| --- | --- |
| Invented citations | The model receives a closed catalogue of provision IDs. Any citation not in the corpus is discarded before rendering. |
| Non-reproducible verdicts | Conflict detection is deterministic: signals are extracted, then obligation pairs are matched by rules. |
| Advice that never gets re-checked | Every solution is linked to findings. The amendment simulator re-runs the matrix and flags stale controls. |
| Quotes that drift from the source | Quotes are read directly from `data/provisions.json`, not generated. Each carries an official source URL. |

The optional Groq layer adds an executive summary, extra reasoning, and implementation detail. It cannot add a statute.

---

## Security posture

- **Strict response headers** — Content Security Policy (no inline scripts), `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, COOP/CORP, HSTS on HTTPS, `nosniff`.
- **Same-origin CORS only** — the API does not answer cross-site origins with a wildcard.
- **Rate limiting** — 45 requests/minute per client IP on analysis and simulation endpoints (`RATE_LIMIT_PER_MINUTE` overrides).
- **Input limits** — 16 KB request cap, 4,000-character feature limit, JSON-only parsing, model names validated before use.
- **Path-traversal guard** — static file resolution is confined to `static/`.
- **No secrets in the browser bundle or repository** — Groq runs server-side from Catalyst environment variables. The optional browser key is held only in `sessionStorage` and sent over HTTPS.
- **No stored user data** — the service has no database and does not log feature text or API keys.
- **Citation allow-list** — unknown provision IDs from the model are rejected; quotes always come from the corpus.

## Architecture

```
Browser (HTML + CSS + vanilla JS)
        │  POST /api/analyze
        ▼
Flask API (app.py)
        ├── Signal extraction        origin / storage / audit / data class
        ├── Deterministic rules      cross-border + localisation + compelled disclosure
        ├── Citation resolver        provision IDs → verbatim text from JSON
        ├── Optional Groq layer      narrative + solutions, citations re-validated
        └── Amendment engine         diff findings, re-score risk, flag stale controls
        ▼
data/provisions.json   (15 curated extracts, 4 jurisdictions)
data/amendments.json   (3 illustrative instruments)
```

No database. The corpus is a versioned JSON file. The frontend is served by the same Flask process, so there is one deployment target.

### API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Service, corpus version, AI mode |
| `GET` | `/api/provisions` | Full evidence library |
| `GET` | `/api/amendments` | Available simulations |
| `POST` | `/api/analyze` | `{ "feature": "...", "jurisdictions": ["IN","EU"] }` |
| `POST` | `/api/simulate` | `{ "feature": "...", "amendment_id": "AMD-IN-TRANSFER" }` |

---

## Run locally

Requirements: Python 3.10–3.13.

```powershell
cd lexforge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>. The UI works without any API key; the badge shows **Deterministic**.

### Enable the AI layer (Groq)

Groq is the primary provider. Set a key from <https://console.groq.com>:

```powershell
$env:GROQ_API_KEY = "your-key"
$env:GROQ_MODEL = "llama-3.3-70b-versatile"   # optional, this is the default
python app.py
```

Gemini remains supported as a fallback. Set `GEMINI_API_KEY` / `GEMINI_MODEL` instead, or use the **Connect Gemini** control in the UI to keep a key only in the browser's session storage.

When a key is present, `/api/analyze` sends the feature plus the *allowed* provision catalogue to the provider and asks for structured JSON. On return:

1. Every `provision_ids` entry is checked against the corpus.
2. Unknown IDs are dropped and counted (`rejected_citations` in `meta`).
3. Quotes are re-attached from the corpus, never taken from the model.
4. Deterministic findings are always retained; the model can add narrative and controls but cannot remove a statutory conflict.

Provider priority: `GROQ_API_KEY` → `GEMINI_API_KEY` → deterministic engine. If the API fails or times out, the request degrades to the deterministic engine without breaking the demo.

If the API is unavailable or slow, the request degrades to the deterministic engine. The demo never breaks.

---

## Deploy to Zoho Catalyst (AppSail)

The repository is already configured for Catalyst AppSail:

- `catalyst.json` links the `LexForgeAPI` AppSail service.
- `app-config.json` uses the `python_3_13` stack, `python3 -u app.py`, and 512 MB.
- Dependencies are vendored into `vendor/` because Catalyst's managed Python runtime does not install `requirements.txt` for you.

```powershell
catalyst login
catalyst init -ni --project LexForge
catalyst appsail:add -ni --name LexForgeAPI --source . --stack python_3_13 --build . --command "python3 -u app.py"
python -m pip install -t vendor -r requirements.txt
catalyst deploy appsail --name LexForgeAPI
```

Set `GROQ_API_KEY` (and optionally `GROQ_MODEL`) under **AppSail → LexForgeAPI → Configurations → Environment Variables** in the console, then redeploy or restart the service. `GEMINI_API_KEY` is also supported as a fallback. Do not commit keys.

The app reads the port Catalyst assigns:

```python
port = int(os.environ.get("X_ZOHO_CATALYST_LISTEN_PORT", 5000))
app.run(host="0.0.0.0", port=port)
```

---

## Deploy to Google Cloud Run

The repository ships a `Dockerfile`, `.dockerignore` and `deploy.ps1` for Cloud Run. You need a Google Cloud project with billing enabled and the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) installed.

```powershell
gcloud auth login
gcloud config set project YOUR_PROJECT_ID
.\deploy.ps1 -Region us-central1
```

If PowerShell blocks local scripts, run it with a per-process policy:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy.ps1 -Region us-central1
```

The script enables the Run and Cloud Build APIs, builds the image from source, deploys the service publicly (`--allow-unauthenticated`), and prints the URL. Cloud Run URLs have the form:

```
https://lexforge-<PROJECT_NUMBER>.<REGION>.run.app
```

Check it with `GET /api/health`, which should return `{"status":"ok", ...}`.

The script finds `gcloud` even when it is not on `PATH`, verifies the active account, project and billing status, enables the required APIs, then deploys and polls `/api/health` before printing the URL. If a step is missing it stops with the exact console link to fix it.

To enable the Groq layer, prefer Secret Manager so the key never lands in a command line or the image:

```powershell
"YOUR_KEY" | gcloud secrets create groq-api-key --data-file=-
.\deploy.ps1 -GroqSecretName groq-api-key
```

Or pass it directly for a quick local deploy (the value is visible to the process):

```powershell
.\deploy.ps1 -GroqApiKey $env:GROQ_API_KEY
```

You can also set `GROQ_API_KEY` in the Cloud Run console and redeploy. The container is stateless, reads the `PORT` variable Cloud Run injects, and scales to zero. The rate limiter is in-memory, so limits apply per instance.

---

## The corpus

| ID | Instrument | Provision | What it governs |
| --- | --- | --- | --- |
| IN-DPDP-3 | DPDP Act 2023 | s.3 | Territorial and extraterritorial scope |
| IN-DPDP-8-5 | DPDP Act 2023 | s.8(5) | Reasonable security safeguards |
| IN-DPDP-8-6 | DPDP Act 2023 | s.8(6) | Breach notification |
| IN-DPDP-16 | DPDP Act 2023 | s.16 | Transfer restriction power |
| IN-DPDP-33 | DPDP Act 2023 | s.33 + Schedule | Penalty up to INR 250 crore |
| IN-RBI-PSD | RBI directive (2018) | para 6 | Payment data stored only in India |
| EU-GDPR-44 | GDPR | Art. 44 | General principle for transfers |
| EU-GDPR-45 | GDPR | Art. 45(1) | Adequacy decisions |
| EU-GDPR-46 | GDPR | Art. 46(1) | Appropriate safeguards |
| EU-GDPR-48 | GDPR | Art. 48 | Foreign disclosure orders |
| EU-GDPR-28 | GDPR | Art. 28(1) | Processor guarantees |
| EU-GDPR-32 | GDPR | Art. 32(1)(a) | Encryption / security |
| SG-PDPA-26 | PDPA 2012 | s.26(1) | Comparable protection abroad |
| US-CCPA-100 | CCPA/CPRA | §1798.100(a) | Notice at collection |
| US-CLOUD-2713 | CLOUD Act | 18 U.S.C. §2713 | Compelled disclosure regardless of location |

Each entry includes the official source URL, source label, retrieval date, plain-language reading, and topic tags. The corpus version is `2026.12`, retrieved 4 December 2026.

**Prototype disclaimer:** extracts are curated for demonstration. Statutory text can be amended or consolidated; the official instrument prevails. LexForge is not legal advice.

### The amendment scenarios

| ID | Scenario | What changes |
| --- | --- | --- |
| `AMD-IN-TRANSFER` | India activates its s.16(1) restriction on US transfers | A dormant power becomes an active prohibition; SCC-only remediation is marked **insufficient**; regional residency survives. |
| `AMD-EU-DPF` | EU reaffirms US Data Privacy Framework adequacy | The Art. 45 adequacy gap resolves for certified importers; the Art. 48 / CLOUD Act conflict persists. |
| `AMD-SG-CERT` | Singapore requires comparability certification | The PDPA finding escalates; the existing contract needs a new evidence artefact. |

The first scenario is the strongest demo: it visibly turns a green recommendation red without changing the feature.

---

## Project layout

```
lexforge/
├── app.py                  thin WSGI entrypoint (python app.py)
├── lexforge/               application package
│   ├── __init__.py         app factory
│   ├── config.py           environment, limits, defaults
│   ├── corpus.py           JSON corpus, lookup tables, evidence projection
│   ├── signals.py          deterministic signal extraction
│   ├── engine.py           findings, remedies, matrix, risk score
│   ├── ai.py               optional Groq / Gemini narrative layer
│   ├── amendments.py       amendment simulator
│   ├── security.py         rate limit, headers, gzip, JSON errors
│   └── routes.py           API + static routes
├── tests/                  pytest suite (engine, API, security, AI rails)
├── .github/workflows/ci.yml
├── data/
│   ├── provisions.json     15 verified statutory extracts
│   └── amendments.json     3 illustrative regulatory changes
├── static/
│   ├── index.html          single-page dark editorial UI
│   ├── styles.css          design system
│   ├── app.js              rendering, evidence drawer, simulator
│   └── favicon.svg
├── vendor/                 vendored Flask dependencies (deploy only)
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml          project metadata + ruff config
├── pytest.ini
├── Dockerfile              Cloud Run image
├── .dockerignore
├── deploy.ps1              one-command Cloud Run deploy
├── catalyst.json
├── app-config.json
└── README.md
```

## Testing

The deterministic engine and the HTTP contract are covered by an offline pytest suite. No API key or network access is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
pytest
ruff check .
```

Coverage report:

```powershell
pytest --cov=lexforge --cov-report=term-missing
```

GitHub Actions runs the same lint and test commands on every push and pull request (`.github/workflows/ci.yml`). Tests assert, among other things:

- the demo scenario always produces the same 6 findings and the same risk score;
- every rendered citation resolves to a verbatim corpus entry;
- unknown model citations are counted and never rendered;
- the amendment simulator does not mutate the base result;
- security headers, same-origin CORS, the 16 KB body cap, JSON 404/405/413 responses and path-traversal protection;
- rate limiting, gzip compression and static cache headers;
- AI model names cannot inject URL paths or query parameters.

## Evaluation criteria

| Criterion | Where it is addressed |
| --- | --- |
| **Code quality** | Package split by responsibility (corpus, signals, engine, AI, amendments, security, routes); type hints and docstrings on public functions; no dead side-channel state; `ruff` clean; single WSGI entrypoint. |
| **Security** | CSP, HSTS, `nosniff`, frame denial, COOP/CORP, same-origin CORS only, 45 req/min per client, 16 KB body cap, 4,000-character feature cap, path-traversal guard, JSON error envelopes, citation allow-list, Gemini key sent in a header (not a URL), no secrets in the repo or browser bundle. |
| **Efficiency** | Corpus parsed once at import; immutable lookup tables; deterministic rules need no model call; gzip for large responses; one-hour static caching; thread-safe rate limiter with periodic bucket sweeping; deep copy only for simulations. |
| **Testing** | Offline pytest suite covering engine, API contract, security and AI guard rails; coverage command documented; CI workflow on every push/PR. |
| **Accessibility** | Skip link, landmark structure, labelled controls, `aria-pressed` toggles, live regions for status and results, focus-visible rings, drawer focus trap and focus restore, table caption/headers, reduced-motion support, contrast-adjusted muted text. |
| **Problem statement alignment** | Every finding is tied to verbatim statutory text and an official source; deterministic verdicts are reproducible; the amendment simulator re-evaluates controls and flags the ones that become insufficient. |

## Accessibility notes

- The page starts with a **Skip to content** link and uses `header`/`nav`/`main`/`footer` landmarks.
- All interactive controls are native buttons, links, inputs or selects, reachable by keyboard.
- Jurisdiction and evidence filters expose `aria-pressed`; health, engine and summary text use live regions.
- The evidence drawer traps focus, closes on `Escape`, and returns focus to the element that opened it.
- `prefers-reduced-motion` disables smooth scrolling, reveal transitions and count-up animation.
- Decorative art (grain, aurora, orbit) is `aria-hidden`.


## Limitations (honest ones)

- The corpus is deliberately small. It covers cross-border transfer, localisation, compelled disclosure, security, breach notification and notice — not the whole of privacy law.
- The deterministic engine is rule-based, not a legal reasoner. It is designed to be inspectable and reproducible.
- The amendment scenarios are illustrative drafts, not enacted law. The UI labels them as simulations.
- No user accounts, persistence or multi-tenant isolation in this sprint.

## License

MIT for the code. Statutory extracts remain the property of their issuing authorities.
