"""
Evaluation script for the Knowledge Base Service.

Runs each ground-truth question through the query API, scores the responses,
and prints a per-question breakdown plus aggregate metrics.

Usage:
    python eval/run_eval.py [--url http://localhost:8000] [--domain legal] [--out results.json]
    python eval/run_eval.py --questions q01 q05 q10   # subset

Scoring (per question):
    key_facts_score  — fraction of expected_key_facts found in the answer (case-insensitive)
    cited            — at least one source citation returned (0/1)
    source_match     — at least one expected_source_file appears in cited sources (0/1)
    sufficient       — LLM reported is_sufficient = True (0/1)
    composite        — weighted: 0.5*key_facts_score + 0.2*cited + 0.2*source_match + 0.1*sufficient
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import httpx

GROUND_TRUTH_PATH = Path(__file__).parent / "ground_truth.json"
QUERY_TIMEOUT = 120  # Ollama can be slow on first inference


# ── Scoring ───────────────────────────────────────────────────────────────────

def score_response(question: dict, response: dict) -> dict:
    answer: str = (response.get("answer") or "").lower()
    sources: list[dict] = response.get("sources") or []
    is_sufficient: bool = response.get("is_sufficient", False)

    expected_facts: list[str] = question.get("expected_key_facts", [])
    facts_found = sum(1 for fact in expected_facts if fact.lower() in answer)
    key_facts_score = facts_found / len(expected_facts) if expected_facts else 0.0

    cited = 1 if sources else 0

    returned_filenames = {(s.get("source_filename") or "").lower() for s in sources}
    expected_sources = [f.lower() for f in question.get("expected_source_files", [])]
    source_match = 1 if any(ef in fn for fn in returned_filenames for ef in expected_sources) else 0

    sufficient = 1 if is_sufficient else 0

    composite = (
        0.50 * key_facts_score
        + 0.20 * cited
        + 0.20 * source_match
        + 0.10 * sufficient
    )

    return {
        "key_facts_score": round(key_facts_score, 3),
        "facts_found": facts_found,
        "facts_total": len(expected_facts),
        "cited": cited,
        "source_match": source_match,
        "sufficient": sufficient,
        "composite": round(composite, 3),
    }


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Eval runner for the Knowledge Base Service")
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--domain", default="legal")
    parser.add_argument("--out", default="eval/results.json")
    parser.add_argument("--questions", nargs="*", help="Run only these question IDs")
    args = parser.parse_args()

    gt = json.loads(GROUND_TRUTH_PATH.read_text())
    questions: list[dict] = gt["questions"]
    if args.questions:
        filter_ids = set(args.questions)
        questions = [q for q in questions if q["id"] in filter_ids]

    query_url = f"{args.url.rstrip('/')}/api/v1/domains/{args.domain}/query"
    print(f"Eval target : {query_url}")
    print(f"Questions   : {len(questions)}")
    print("-" * 80)

    results: list[dict] = []
    total_start = time.time()

    for q in questions:
        qid = q["id"]
        question_text = q["question"]
        print(f"\n[{qid}] {question_text}")

        t0 = time.time()
        try:
            resp = httpx.post(
                query_url,
                json={"query": question_text},
                timeout=QUERY_TIMEOUT,
            )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            elapsed = time.time() - t0
        except httpx.HTTPStatusError as e:
            print(f"  ERROR: HTTP {e.response.status_code} — {e.response.text[:200]}")
            results.append({"id": qid, "question": question_text,
                            "error": f"HTTP {e.response.status_code}", "scores": None})
            continue
        except Exception as e:
            print(f"  ERROR: {e}")
            results.append({"id": qid, "question": question_text, "error": str(e), "scores": None})
            continue

        scores = score_response(q, data)
        raw_answer = data.get("answer") or ""
        preview = raw_answer[:120].replace("\n", " ")
        print(f"  answer    : {preview}{'...' if len(raw_answer) > 120 else ''}")
        print(f"  sources   : {len(data.get('sources') or [])} cited")
        print(
            f"  scores    : key_facts={scores['key_facts_score']:.2f} "
            f"({scores['facts_found']}/{scores['facts_total']})  "
            f"cited={scores['cited']}  source_match={scores['source_match']}  "
            f"sufficient={scores['sufficient']}  composite={scores['composite']:.2f}"
        )
        print(f"  latency   : {elapsed:.1f}s")

        results.append({
            "id": qid,
            "question": question_text,
            "answer": raw_answer,
            "sources": [s.get("source_filename") for s in (data.get("sources") or [])],
            "is_sufficient": data.get("is_sufficient"),
            "confidence": data.get("confidence"),
            "latency_s": round(elapsed, 2),
            "scores": scores,
            "notes": q.get("notes", ""),
        })

    # ── Aggregate ─────────────────────────────────────────────────────────────
    total_elapsed = time.time() - total_start
    valid = [r for r in results if r.get("scores") is not None]

    def avg(key: str) -> float:
        vals = [r["scores"][key] for r in valid]
        return sum(vals) / len(vals) if vals else 0.0

    print("\n" + "=" * 80)
    print("AGGREGATE RESULTS")
    print("=" * 80)
    print(f"  Questions run       : {len(results)}")
    print(f"  Errors              : {len(results) - len(valid)}")
    print(f"  Avg key_facts_score : {avg('key_facts_score'):.3f}")
    print(f"  Avg cited           : {avg('cited'):.3f}")
    print(f"  Avg source_match    : {avg('source_match'):.3f}")
    print(f"  Avg sufficient      : {avg('sufficient'):.3f}")
    print(f"  Avg composite       : {avg('composite'):.3f}")
    print(f"  Total elapsed       : {total_elapsed:.1f}s")

    print("\nPER-QUESTION COMPOSITE SCORES")
    print(f"  {'ID':<6} {'Composite':>9}  {'KeyFacts':>8}  {'Cited':>5}  {'SrcMatch':>8}  Notes")
    print(f"  {'-'*6} {'-'*9}  {'-'*8}  {'-'*5}  {'-'*8}  {'-'*20}")
    for r in results:
        sc = r.get("scores")
        if sc:
            print(
                f"  {r['id']:<6} {sc['composite']:>9.2f}  "
                f"{sc['key_facts_score']:>8.2f}  {sc['cited']:>5}  "
                f"{sc['source_match']:>8}  {r.get('notes','')[:40]}"
            )
        else:
            print(f"  {r['id']:<6} {'ERROR':>9}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"\nResults written to: {out}")


if __name__ == "__main__":
    main()
