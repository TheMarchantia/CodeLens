"""
CodeLens API.

Groq-powered serverless backend for Vercel. The Groq API key is read from the
GROQ_API_KEY environment variable (set it in Vercel's Environment Variables,
or export it locally before running uvicorn) — it is never sent from or
returned to the client.
"""
from __future__ import annotations

import ast
import json
import os
import sys
import time
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from groq import Groq
from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from analyzer import analyze_block
from code_parser import extract_code_blocks, validate_python_syntax
from formatter import format_with_black
from inserter import insert_comments

app = FastAPI(title="CodeLens API", version="3.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

DEFAULT_MODEL = "openai/gpt-oss-20b"
MAX_SOURCE_CHARS = 120_000
MAX_BLOCKS = 50

_groq_client: Groq | None = None


def _get_groq_client() -> Groq:
    """Lazily builds a singleton Groq client from the GROQ_API_KEY env var."""
    global _groq_client
    if _groq_client is None:
        key = os.environ.get("GROQ_API_KEY", "").strip()
        if not key:
            raise HTTPException(
                status_code=500,
                detail="GROQ_API_KEY is not configured on the server.",
            )
        _groq_client = Groq(api_key=key)
    return _groq_client

SYSTEM_PROMPT = """You are a senior Python engineer writing concise documentation comments.

Your task is to write EXACTLY ONE useful comment for the supplied Python function,
async function, or class.

Rules:
- Explain PURPOSE and meaningful behavior, not obvious syntax.
- Be strictly faithful to the supplied code and structural metadata.
- Never invent algorithms, guarantees, side effects, performance claims, concurrency,
  security properties, or design patterns.
- Do not call a fixed retry delay "exponential backoff".
- Mention important validation, exceptions, caching, retries, recursion, I/O,
  shared state, aggregation, generators, decorators, or async behavior only when
  actually present and meaningful.
- For decorators, describe the behavior added by the decorator.
- For classes, describe the class responsibility as a whole.
- Do not merely restate an assignment, loop, or function name.
- Do not start with "This function" or "This class" unless needed.
- Return one concise sentence or sentence-like line.
- Do not include '#', Markdown, quotes, bullets, or line breaks.
- Maximum 22 words.
"""

class GenerateRequest(BaseModel):
    code: str = Field(min_length=1, max_length=MAX_SOURCE_CHARS)
    skip_trivial: bool = False
    top_level_only: bool = False

def _json_event(event_type: str, data: dict) -> str:
    return f"data: {json.dumps({'type': event_type, 'data': data}, ensure_ascii=False)}\n\n"

def _clean(text: str) -> str:
    text = (text or "").strip()
    text = text.replace("```python", "").replace("```", "")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text = " ".join(lines)
    text = text.lstrip("# ").strip().strip("\"'`")
    text = text.removeprefix("Comment:").strip()
    if not text:
        return "No description available."
    text = " ".join(text.split())
    text = text.rstrip(".!?;: ")
    return (text[:1].upper() + text[1:]) + "."

def _class_outline(source: str) -> str:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    node = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)), None)
    if not node:
        return source
    bases = ", ".join(ast.unparse(b) for b in node.bases) or "object"
    lines = [f"class {node.name}({bases}):"]
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            prefix = "async def" if isinstance(item, ast.AsyncFunctionDef) else "def"
            try:
                args = ast.unparse(item.args)
            except Exception:
                args = ", ".join(a.arg for a in item.args.args)
            lines.append(f"    {prefix} {item.name}({args}): ...")
    if len(lines) == 1:
        lines.append("    ...")
    return "\n".join(lines)

def _prompt_for(block) -> str:
    metrics = analyze_block(block.source, block.name, block.kind)
    structural = metrics.to_context_string()
    code = block.source
    if block.kind == "class":
        code = _class_outline(code)
    return (
        f"Write ONE useful comment for this Python {block.kind} `{block.name}`.\n"
        f"Structural metadata: {structural}\n"
        "Prioritize semantic purpose and non-obvious behavior. Be precise.\n\n"
        f"Code:\n{code}"
    )

def _completion(client: Groq, block) -> str:
    response = client.chat.completions.create(
        model=DEFAULT_MODEL,
        messages=[
            {
                "role": "user",
                "content": f"{SYSTEM_PROMPT}\n\n{_prompt_for(block)}",
            },
        ],
        temperature=0.2,
        top_p=0.95,
        max_completion_tokens=256,
        reasoning_effort="low",
        include_reasoning=False,
        stream=False,
    )

    message = response.choices[0].message
    content = message.content or ""

    if not content.strip():
        raise RuntimeError("Groq returned an empty response.")

    return _clean(content)

def _metrics_payload(block) -> dict:
    m = analyze_block(block.source, block.name, block.kind)
    return {
        "name": block.name,
        "kind": block.kind,
        "start_line": block.start_line,
        "end_line": block.end_line,
        "complexity": m.cyclomatic_complexity,
        "complexity_label": m.complexity_label(),
        "param_names": m.param_names,
        "param_count": m.param_count,
        "is_async": m.is_async,
        "has_yield": m.has_yield,
        "raises": m.raises,
        "decorators": m.decorator_names,
        "max_nesting_depth": m.max_nesting_depth,
        "source": block.source,
    }

def _report(blocks, comments, metrics, elapsed, model):
    payload = {
        "product": "CodeLens",
        "model": model,
        "elapsed_seconds": round(elapsed, 2),
        "blocks": [
            {
                **metrics[b.start_line],
                "comment": comments.get(b.start_line, ""),
            }
            for b in blocks
        ],
    }
    return payload

@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "CodeLens API"}

@app.post("/api/generate")
async def generate(req: GenerateRequest):
    code = req.code
    if not validate_python_syntax(code):
        raise HTTPException(status_code=400, detail="Invalid Python syntax.")
    blocks = extract_code_blocks(
        code,
        skip_trivial=req.skip_trivial,
        top_level_only=req.top_level_only,
    )
    if not blocks:
        raise HTTPException(status_code=400, detail="No functions or classes found.")
    if len(blocks) > MAX_BLOCKS:
        raise HTTPException(
            status_code=400,
            detail=f"Too many code blocks ({len(blocks)}). Maximum is {MAX_BLOCKS}.",
        )

    client = _get_groq_client()

    async def stream() -> AsyncIterator[str]:
        started = time.perf_counter()
        comments: dict[int, str] = {}
        metrics: dict[int, dict] = {}
        yield _json_event("start", {"total": len(blocks), "model": DEFAULT_MODEL})

        for index, block in enumerate(blocks, start=1):
            metrics[block.start_line] = _metrics_payload(block)
            try:
                comment = _completion(client, block)
            except Exception as exc:
                comment = f"Generation failed: {type(exc).__name__}: {exc}"
            comments[block.start_line] = comment
            yield _json_event(
                "block",
                {
                    **metrics[block.start_line],
                    "index": index,
                    "total": len(blocks),
                    "comment": comment,
                },
            )

        final_code, formatted = format_with_black(
            insert_comments(code, blocks, comments)
        )
        elapsed = time.perf_counter() - started
        report = _report(blocks, comments, metrics, elapsed, DEFAULT_MODEL)
        yield _json_event(
            "done",
            {
                "final_code": final_code,
                "formatted": formatted,
                "block_count": len(blocks),
                "elapsed_seconds": round(elapsed, 2),
                "report": report,
            },
        )

    return StreamingResponse(
        stream(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


# Vercel routes every request (not just /api/*) to this app, so the frontend
# is served here too. This mount is registered last, after all /api/* routes,
# so those still take priority; everything else falls through to the static
# files in public/ (index.html, style.css, app.js).
app.mount(
    "/", StaticFiles(directory=os.path.join(ROOT, "public"), html=True), name="static"
)
