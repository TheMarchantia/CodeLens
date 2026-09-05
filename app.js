const $ = (id) => document.getElementById(id);
const API_BASE =
  (location.hostname === "127.0.0.1" || location.hostname === "localhost") &&
  location.port === "5500"
    ? "http://127.0.0.1:8000"
    : "";

function apiUrl(path) {
  return `${API_BASE}${path}`;
}

const SAMPLE = `import asyncio
from dataclasses import dataclass, field

@dataclass
class Transaction:
    user_id: int
    amount: float
    category: str
    metadata: dict = field(default_factory=dict)

    def is_valid(self) -> bool:
        return self.user_id > 0 and self.amount > 0 and bool(self.category.strip())


class TransactionProcessor:
    def __init__(self, limit: float):
        self.limit = limit
        self.transactions = []

    def add_transaction(self, transaction: Transaction) -> None:
        if not transaction.is_valid():
            raise ValueError("Invalid transaction")
        if transaction.amount > self.limit:
            raise ValueError("Transaction exceeds limit")
        self.transactions.append(transaction)

    async def process(self, batch):
        await asyncio.sleep(0.1)
        for transaction in batch:
            try:
                self.add_transaction(transaction)
            except ValueError as error:
                print(f"Skipped transaction: {error}")
        return self.transactions
`;

const state = {
  finalCode: "",
  report: null,
  blocks: [],
  busy: false,
};

const OUTPUT_PLACEHOLDER = "Generated code will appear here...";

function escapeCodeHtml(str) {
  return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// Finds the index of a "#" that starts a comment, ignoring "#" inside
// string literals (tracks a simple quote state, honoring backslash escapes).
function findCommentIndex(line) {
  let inString = false;
  let quoteChar = "";
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (inString) {
      if (c === "\\") { i++; continue; }
      if (c === quoteChar) inString = false;
    } else if (c === '"' || c === "'") {
      inString = true;
      quoteChar = c;
    } else if (c === "#") {
      return i;
    }
  }
  return -1;
}

function renderOutputCode(code) {
  const el = $("codeOutput");
  if (!code) {
    el.innerHTML = `<span class="placeholder">${OUTPUT_PLACEHOLDER}</span>`;
    return;
  }
  el.innerHTML = code.split("\n").map(line => {
    const esc = escapeCodeHtml(line);
    const idx = findCommentIndex(esc);
    if (idx === -1) return esc;
    return `${esc.slice(0, idx)}<span class="cmt">${esc.slice(idx)}</span>`;
  }).join("\n");
}

function toast(message, isError = false) {
  const el = $("toast");
  el.textContent = message;
  el.style.borderColor = isError ? "rgba(255,113,113,.35)" : "";
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 3200);
}

function setStatus(text, error = false) {
  $("serviceStatus").innerHTML = `<i></i> ${text}`;
  $("serviceStatus").style.color = error ? "#ff8e8e" : "";
  $("serviceStatus").querySelector("i").style.background = error ? "#ff7171" : "";
  $("serviceStatus").querySelector("i").style.boxShadow = error ? "0 0 10px #ff7171" : "";
}

function setBusy(on) {
  state.busy = on;
  $("generateBtn").disabled = on;
  $("generateBtn").textContent = on ? "Generating…" : "⚡ Generate Comments";
  $("generateBtn").style.opacity = on ? ".75" : "";
}

function downloadBlob(name, content, type) {
  const blob = new Blob([content], {type});
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 500);
}

function escapeHtml(value = "") {
  return value.replace(/[&<>"']/g, c => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#039;" }[c]));
}

function renderBlocks(blocks) {
  const host = $("blockExplorer");
  if (!blocks.length) {
    host.className = "empty";
    host.textContent = "Generate comments to explore your functions and classes.";
    return;
  }
  host.className = "block-list";
  host.innerHTML = blocks.map(b => `
    <article class="block-card">
      <div class="block-top">
        <div class="block-name">${escapeHtml(b.name)}</div>
        <span class="tag ${b.kind === "class" ? "cls" : ""}">${b.kind}</span>
      </div>
      <div class="block-meta">
        <span>L${b.start_line}–${b.end_line}</span>
        <span>complexity ${b.complexity} · ${escapeHtml(b.complexity_label)}</span>
        ${b.is_async ? "<span>async</span>" : ""}
        ${b.param_count ? `<span>${b.param_count} params</span>` : ""}
        ${b.decorators?.length ? `<span>@${escapeHtml(b.decorators.join(", @"))}</span>` : ""}
      </div>
      <div class="block-comment"><b>#</b> ${escapeHtml(b.comment || "")}</div>
    </article>
  `).join("");
}

function renderStats(report) {
  const blocks = report?.blocks || [];
  const avg = blocks.length ? blocks.reduce((a,b)=>a+b.complexity,0)/blocks.length : 0;
  const asyncCount = blocks.filter(b=>b.is_async).length;
  const classCount = blocks.filter(b=>b.kind === "class").length;
  const fnCount = blocks.filter(b=>b.kind === "function").length;
  $("stats").innerHTML = [
    ["Blocks", blocks.length, "annotated definitions"],
    ["Functions", fnCount, "functions / methods"],
    ["Classes", classCount, "class definitions"],
    ["Avg complexity", avg.toFixed(1), "cyclomatic"],
    ["Async blocks", asyncCount, "async functions"],
    ["Time", `${report?.elapsed_seconds ?? 0}s`, "end-to-end"],
  ].map(([label,value,small])=>`<div class="stat"><div class="label">${label}</div><div class="value">${value}</div><small>${small}</small></div>`).join("");
}

async function generate() {
  if (state.busy) return;
  const code = $("codeInput").value;
  if (!code.trim()) return toast("Paste Python code or upload a .py file.", true);

  setBusy(true); setStatus("Generating…");
  $("progress").innerHTML = `<div class="bar"><div class="fill" id="progressFill" style="width:0%"></div></div><div id="progressText">Preparing analysis…</div>`;

  try {
    const res = await fetch(apiUrl("/api/generate"), {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({
        code,
        skip_trivial: $("skipTrivial").checked,
        top_level_only: $("topLevelOnly").checked,
      }),
    });
    if (!res.ok) {
      let detail = "Generation failed.";
      try { const body = await res.json(); detail = body.detail || detail; } catch {}
      throw new Error(detail);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream:true});
      const parts = buffer.split("\n\n");
      buffer = parts.pop();

      for (const part of parts) {
        if (!part.startsWith("data: ")) continue;
        const event = JSON.parse(part.slice(6));
        const d = event.data || {};

        if (event.type === "start") {
          $("progressText").textContent = `Analyzing ${d.total} block(s) with ${d.model}`;
        } else if (event.type === "block") {
          state.blocks.push(d);
          renderBlocks(state.blocks);
          const pct = Math.round(d.index / d.total * 100);
          $("progressFill").style.width = `${pct}%`;
          $("progressText").textContent = `${d.index}/${d.total} · ${d.name}`;
        } else if (event.type === "done") {
          state.finalCode = d.final_code || "";
          state.report = d.report || null;
          renderOutputCode(state.finalCode);
          $("timing").textContent = `${d.block_count} blocks · ${d.elapsed_seconds}s`;
          renderStats(state.report);
          renderBlocks(state.blocks);
          $("progressText").textContent = `Done · ${d.block_count} block(s) annotated`;
          setStatus("Ready");
          toast("Comments generated successfully.");
        } else if (event.type === "error") {
          throw new Error(d.message || "Generation failed.");
        }
      }
    }
  } catch (err) {
    $("progress").classList.add("error");
    $("progress").textContent = err.message;
    setStatus("Error", true);
    toast(err.message, true);
  } finally {
    setBusy(false);
  }
}

$("sampleBtn").addEventListener("click", () => $("codeInput").value = SAMPLE);
$("fileInput").addEventListener("change", async e => {
  const file = e.target.files?.[0];
  if (!file) return;
  $("codeInput").value = await file.text();
  toast(`${file.name} loaded.`);
});
$("generateBtn").addEventListener("click", generate);
$("clearBtn").addEventListener("click", () => {
  $("codeInput").value = "";
  renderOutputCode("");
  $("progress").textContent = "";
  state.finalCode = ""; state.report = null; state.blocks = [];
  renderBlocks([]); renderStats({blocks:[]});
  setStatus("Ready");
});
$("copyBtn").addEventListener("click", async () => {
  if (!state.finalCode) return toast("Generate comments first.", true);
  await navigator.clipboard.writeText(state.finalCode);
  toast("Copied commented code.");
});
$("downloadBtn").addEventListener("click", () => {
  if (!state.finalCode) return toast("Generate comments first.", true);
  downloadBlob("commented_code.py", state.finalCode, "text/x-python;charset=utf-8");
});
$("downloadMd").addEventListener("click", () => {
  if (!state.report) return toast("Generate comments first.", true);
  const lines = ["# CodeLens — Comment Report", "", `Model: ${state.report.model}`, ""];
  for (const b of state.report.blocks) {
    lines.push(`## ${b.name} (${b.kind})`, "", `- Lines: ${b.start_line}–${b.end_line}`, `- Complexity: ${b.complexity} (${b.complexity_label})`, `- Comment: ${b.comment}`, "");
  }
  downloadBlob("comment_report.md", lines.join("\n"), "text/markdown;charset=utf-8");
});
$("downloadJson").addEventListener("click", () => {
  if (!state.report) return toast("Generate comments first.", true);
  downloadBlob("comment_metadata.json", JSON.stringify(state.report, null, 2), "application/json;charset=utf-8");
});
document.querySelectorAll(".tab").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    $(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

renderStats({blocks:[]});
renderBlocks([]);
