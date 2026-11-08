"""Run the real proof-review role on authored cases, separate from learner data.

Requires explicit --live plus process environment credentials. Incurs API costs.
This is a small diagnostic set, not a calibrated educational benchmark.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from proof_learning.agents import ProofReviewer
from proof_learning.curriculum import BY_ID, TOPICS
from proof_learning.provider import ResponsesProvider


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Actually call the configured model (paid API usage).")
    parser.add_argument("--output", default="data/reviewer-evaluation.json")
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to explicitly run real model calls. No simulated accuracy is reported.")
    key, model = os.getenv("OPENAI_API_KEY", ""), os.getenv("OPENAI_MODEL", "")
    if not key or not model:
        parser.error("Set OPENAI_API_KEY and OPENAI_MODEL in your environment first.")
    cases = json.loads((Path(__file__).resolve().parents[1] / "evals/proof_cases.json").read_text(encoding="utf-8"))
    reviewer = ProofReviewer(ResponsesProvider(key, model))
    results = []
    for case in cases:
        review, trace = reviewer.review(BY_ID[case["item_id"]], case["answer"], list(TOPICS))
        results.append({**case, "review": review.model_dump(), "trace": trace})
        print(case["id"], "expected=" + case["expected"], "observed=" + review.verdict)
    summary = {
        "cases": len(results),
        "matched": sum(r["review"]["verdict"] == r["expected"] for r in results),
        "false_passes": sum(r["expected"] != "pass" and r["review"]["verdict"] == "pass" for r in results),
        "abstentions": sum(r["review"]["verdict"] == "uncertain" for r in results),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"model": model, "at": datetime.now(timezone.utc).isoformat(),
                                  "summary": summary, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    print("Saved:", output)


if __name__ == "__main__":
    main()
