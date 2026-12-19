"""
evaluate.py
-----------
Evaluation harness for CodeLens: runs AST extraction + structural metadata
analysis (`code_parser.py`, `analyzer.py`, `api/index.py`) with the Groq API
across curated Python test cases and scores generated comments using:
  - ROUGE-1 / ROUGE-L  (n-gram overlap)
  - BLEU               (precision-focused n-gram metric)
  - BERTScore          (optional contextual semantic similarity)

The sample suite covers standalone functions, OOP class methods (where an
earlier fine-tuned CodeT5 baseline exhibited ~40% hallucination/error rates),
file I/O helpers, and async functions.

Usage:
    set GROQ_API_KEY=your-key-here
    pip install -r requirements-eval.txt
    python evaluate.py
"""
from __future__ import annotations

import os
from typing import List, Optional, Tuple

from groq import Groq
from nltk.translate.bleu_score import SmoothingFunction, sentence_bleu
from rouge_score import rouge_scorer

from api.index import DEFAULT_MODEL, SYSTEM_PROMPT, _clean, _prompt_for
from code_parser import extract_code_blocks


SAMPLE_PAIRS: List[Tuple[str, str]] = [
    # --- Standalone functions ---
    (
        "def add(a, b):\n    return a + b",
        "Return the sum of two numbers.",
    ),
    (
        "def is_even(n):\n    return n % 2 == 0",
        "Check whether a number is even.",
    ),
    (
        "def reverse_string(s):\n    return s[::-1]",
        "Return the reverse of the given string.",
    ),
    (
        "def find_max(numbers):\n"
        "    max_value = numbers[0]\n"
        "    for n in numbers:\n"
        "        if n > max_value:\n"
        "            max_value = n\n"
        "    return max_value",
        "Return the largest value in a list of numbers.",
    ),
    (
        "def factorial(n):\n"
        "    if n <= 1:\n"
        "        return 1\n"
        "    return n * factorial(n - 1)",
        "Recursively compute the factorial of a number.",
    ),
    # --- Class methods (where earlier CodeT5 baseline hallucinated) ---
    (
        "def __init__(self, student_id, name, marks):\n"
        "    self.student_id = student_id\n"
        "    self.name = name\n"
        "    self.marks = marks",
        "Initialize a Student with an ID, name, and list of marks.",
    ),
    (
        "def average(self):\n"
        "    if not self.marks:\n"
        "        return 0\n"
        "    return sum(self.marks) / len(self.marks)",
        "Return the average of the student marks.",
    ),
    (
        "def grade(self):\n"
        "    avg = self.average()\n"
        "    if avg >= 90:\n"
        "        return 'A'\n"
        "    elif avg >= 75:\n"
        "        return 'B'\n"
        "    elif avg >= 60:\n"
        "        return 'C'\n"
        "    elif avg >= 40:\n"
        "        return 'D'\n"
        "    return 'F'",
        "Return a letter grade based on the student average marks.",
    ),
    (
        "def to_dict(self):\n"
        "    return {\n"
        "        'id': self.student_id,\n"
        "        'name': self.name,\n"
        "        'marks': self.marks,\n"
        "        'average': round(self.average(), 2),\n"
        "        'grade': self.grade(),\n"
        "    }",
        "Return a dictionary representation of the student record.",
    ),
    # --- OOP / structural & file I/O ---
    (
        "class Counter:\n"
        "    def __init__(self):\n"
        "        self.count = 0\n\n"
        "    def increment(self):\n"
        "        self.count += 1\n"
        "        return self.count",
        "A simple counter class that tracks and increments a count.",
    ),
    (
        "def load_students(filename):\n"
        "    try:\n"
        "        with open(filename, 'r') as file:\n"
        "            data = json.load(file)\n"
        "        students = []\n"
        "        for item in data:\n"
        "            students.append(Student(item['id'], item['name'], item['marks']))\n"
        "        return students\n"
        "    except FileNotFoundError:\n"
        "        return []",
        "Load and return a list of Student objects from a JSON file.",
    ),
    (
        "def save_report(students, filename):\n"
        "    report = [s.to_dict() for s in students]\n"
        "    with open(filename, 'w') as file:\n"
        "        json.dump(report, file, indent=4)",
        "Serialize all students to a JSON report file.",
    ),
    # --- Async ---
    (
        "async def fetch_data(url: str, session) -> dict:\n"
        "    async with session.get(url) as response:\n"
        "        response.raise_for_status()\n"
        "        return await response.json()",
        "Asynchronously fetch and return JSON data from a URL.",
    ),
]


def _ensure_nltk_punkt() -> None:
    import nltk

    for resource in ("punkt", "punkt_tab"):
        try:
            nltk.data.find(f"tokenizers/{resource}")
        except LookupError:
            nltk.download(resource, quiet=True)


def _compute_bertscore(predictions: List[str], references: List[str]) -> Optional[List[float]]:
    """Compute optional BERTScore F1 if bert_score is installed."""
    try:
        from bert_score import score as bert_score_fn

        _, _, f1 = bert_score_fn(predictions, references, lang="en", verbose=False)
        return f1.tolist()
    except ImportError:
        return None


def _generate_comment(client: Groq, code: str, model: str) -> str:
    blocks = extract_code_blocks(code)
    if not blocks:
        return "No code block extracted."
    prompt = _prompt_for(blocks[0])
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "user", "content": f"{SYSTEM_PROMPT}\n\n{prompt}"},
        ],
        temperature=0.2,
        top_p=0.95,
        max_completion_tokens=256,
        stream=False,
    )
    raw = response.choices[0].message.content or ""
    return _clean(raw)


def evaluate(model: str = DEFAULT_MODEL, n_samples: int = len(SAMPLE_PAIRS)) -> None:
    """Run AST-enriched Groq inference across SAMPLE_PAIRS and report ROUGE/BLEU."""
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        print("ERROR: GROQ_API_KEY environment variable is not set.")
        return

    _ensure_nltk_punkt()
    client = Groq(api_key=api_key)
    scorer = rouge_scorer.RougeScorer(["rouge1", "rougeL"], use_stemmer=True)
    smoothing = SmoothingFunction().method1

    pairs = SAMPLE_PAIRS[:n_samples]
    rouge1_scores, rougeL_scores, bleu_scores = [], [], []
    predictions, references_list = [], []

    print(f"Evaluating {len(pairs)} sample(s) using model '{model}'...\n")

    for i, (code, reference) in enumerate(pairs, start=1):
        prediction = _generate_comment(client, code, model=model)
        rouge_result = scorer.score(reference, prediction)
        r1 = rouge_result["rouge1"].fmeasure
        rl = rouge_result["rougeL"].fmeasure
        bleu = sentence_bleu(
            [reference.split()],
            prediction.split(),
            smoothing_function=smoothing,
        )

        rouge1_scores.append(r1)
        rougeL_scores.append(rl)
        bleu_scores.append(bleu)
        predictions.append(prediction)
        references_list.append(reference)

        print(
            f"[{i:02d}/{len(pairs)}] ROUGE-1: {r1:.3f} | ROUGE-L: {rl:.3f} | BLEU: {bleu:.3f}\n"
            f"         Ref : {reference}\n"
            f"         Gen : {prediction}\n"
        )

    bert_scores = _compute_bertscore(predictions, references_list)

    print("=" * 60)
    print("EVALUATION SUMMARY")
    print("=" * 60)
    print(f"Model             : {model} (Groq API)")
    print(f"Samples evaluated : {len(pairs)}")
    print(f"Average ROUGE-1   : {sum(rouge1_scores) / len(rouge1_scores):.4f}")
    print(f"Average ROUGE-L   : {sum(rougeL_scores) / len(rougeL_scores):.4f}")
    print(f"Average BLEU      : {sum(bleu_scores) / len(bleu_scores):.4f}")
    if bert_scores:
        print(f"Average BERTScore : {sum(bert_scores) / len(bert_scores):.4f}")
    else:
        print("BERTScore         : optional (pip install bert-score)")
    print("=" * 60)


if __name__ == "__main__":
    evaluate()
