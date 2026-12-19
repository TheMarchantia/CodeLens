# CodeLens — Public Groq Edition

A free-deployment-ready public version of CodeLens. It keeps the AST analysis,
comment insertion and Black formatting pipeline, but removes the local
Ollama/Gradio dependency.

## Architecture

Browser (static HTML/CSS/JS)
→ `/api/generate` (Vercel Python + FastAPI)
→ Groq API
→ browser downloads the generated artifacts

The user enters **their own Groq API key**. CodeLens does not persist the key,
does not put it in source control, and does not include a default server secret.

## Deploy on Vercel

1. Create a GitHub repository and upload the contents of this folder.
2. Import that repository into Vercel.
3. Deploy with the default settings.
4. Open the generated URL.
5. Paste a Groq API key into the UI.

No Ollama installation is required on the deployment machine.

### Local test

Install dependencies:

```bash
python -m venv venv
# Windows
venv\Scripts\activate
pip install -r requirements.txt
```

Run locally:

```bash
uvicorn api.index:app --reload --port 8000
```

Serve the static frontend from another terminal, for example with:

```bash
python -m http.server 3000
```

For an exact Vercel-style local environment, install the Vercel CLI and use:

```bash
vercel dev
```

## Groq API key handling

The public UI asks for the user's own key. The key is sent over HTTPS to the
CodeLens API endpoint for the generation request. The server code never writes
the key to disk and never includes it in the response.

Do not hard-code a Groq key in this repository.

Groq provides official Python client libraries and an OpenAI-compatible API.
See the official Groq documentation for current models and API usage.

## Current model defaults

The UI starts with a production-capable Groq model and can be changed in the
dropdown. The model list in this version includes:

- `openai/gpt-oss-20b`
- `openai/gpt-oss-120b`
- `llama-3.3-70b-versatile`
- `llama-3.1-8b-instant`

Update the list in `api/index.py` when you want to change the public defaults.

## Evaluation & Model Evolution

CodeLens evolved from an earlier local CodeT5/Ollama prototype into a lightweight AST-enriched FastAPI + Groq API pipeline:
* **Baseline Remediation:** Benchmark testing on OOP class methods, async helpers, and file-I/O utilities exposed ~40% hallucination/error rates on an earlier small CodeT5 baseline. Replacing it with Python `ast` structural metadata extraction (`analyzer.py` + `code_parser.py`) paired with structured Groq API prompting eliminated class-context drift.
* **Automated Quality Metrics (`evaluate.py`):** Evaluates generated comments against curated reference pairs using **ROUGE-1 / ROUGE-L**, **BLEU**, and optional **BERTScore**.

Run the local evaluation benchmark (requires `GROQ_API_KEY`):
```bash
pip install -r requirements-eval.txt
python evaluate.py
```

## Notes for a free public demo

The hosted app itself does not run an LLM. Groq handles inference, so the
Vercel function only performs parsing/analysis plus the API call.

The implementation uses a streaming response so progress can be shown while
the function is generating comments.

For a portfolio/personal deployment, Vercel Hobby is currently the free tier.
Review Vercel's current plan terms before using the deployment for commercial
work.

## Project layout

```text
codelens_public/
├── index.html
├── style.css
├── app.js
├── requirements.txt
├── requirements-eval.txt
├── api/
│   └── index.py
├── code_parser.py
├── analyzer.py
├── inserter.py
├── formatter.py
├── evaluate.py
└── README.md
```
