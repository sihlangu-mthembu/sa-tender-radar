"""Score Tender Q&A on the saved test set.

Deterministic: tender hit@k (a chunk from the right tender was retrieved), chunk hit@k (the exact gold chunk),
refusal rate on unanswerable questions, citation rate.
RAGAS (Gemini as judge): faithfulness, context recall, factual correctness against the reference answer.
"""
import json
import math
import os
import statistics
import sys
import time

sys.path.insert(0, "qa")
from tenderqa.graph import K, MAX_DISTANCE, NOT_FOUND, ask  # noqa: E402
from tenderqa.models import CHAT_MODEL, EMBED_MODEL, chat  # noqa: E402
from tenderqa.store import stats  # noqa: E402

JUDGE = os.environ.get("GEMINI_JUDGE_MODEL", CHAT_MODEL)
items = [json.loads(l) for l in open("qa/eval/testset.jsonl")]
rows = []
for it in items:
    r = ask(it["question"])
    refused = NOT_FOUND.lower()[:30] in r["answer"].lower()
    got = [x["ocid"] for x in r["retrieved"]]
    rows.append({**{k: it[k] for k in ("id", "type", "question", "reference")}, "answer": r["answer"],
                 "refused": refused, "cited": len(r["sources"]), "grounded": r["grounded"],
                 "tender_hit": it.get("gold_ocid") in got if it["type"] == "answerable" else None,
                 "chunk_hit": it.get("gold_chunk") in [x["chunk_id"] for x in r["retrieved"]] if it["type"] == "answerable" else None,
                 "top_distance": r["retrieved"][0]["distance"] if r["retrieved"] else None,
                 "contexts": r["contexts"]})
    print(it["id"], "refused" if refused else f"cited={len(r['sources'])}", r["answer"][:100].replace("\n", " "))

ans = [r for r in rows if r["type"] == "answerable"]
una = [r for r in rows if r["type"] == "unanswerable"]
mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731

# ---- RAGAS ----
ragas_scores, ragas_error = {}, None
try:
    from ragas import EvaluationDataset, RunConfig, evaluate
    from ragas.dataset_schema import SingleTurnSample
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics._context_recall import LLMContextRecall
    from ragas.metrics._factual_correctness import FactualCorrectness
    from ragas.metrics._faithfulness import Faithfulness

    samples = [SingleTurnSample(user_input=r["question"], response=r["answer"], reference=r["reference"],
                                retrieved_contexts=r["contexts"] or [""]) for r in ans]
    t0 = time.time()
    res = evaluate(EvaluationDataset(samples=samples),
                   metrics=[Faithfulness(), LLMContextRecall(), FactualCorrectness(mode="f1")],
                   llm=LangchainLLMWrapper(chat(JUDGE)),
                   run_config=RunConfig(max_workers=2, timeout=300, max_retries=8, max_wait=90), show_progress=False)
    df = res.to_pandas()
    for col in df.columns:
        if col in ("faithfulness", "context_recall") or col.startswith("factual_correctness"):
            vals = [float(v) for v in df[col] if v is not None and not math.isnan(float(v))]
            ragas_scores[col] = {"mean": mean(vals), "scored": len(vals)}
            for r, v in zip(ans, df[col]):
                r[col] = None if v is None or math.isnan(float(v)) else round(float(v), 3)
    print(f"RAGAS done in {time.time() - t0:.0f}s: {ragas_scores}")
except Exception as e:  # keep the deterministic results even if the judge fails
    ragas_error = f"{type(e).__name__}: {e}"[:400]
    print("RAGAS failed:", ragas_error)

ans_dist = [r["top_distance"] for r in ans if r["top_distance"] is not None]
una_dist = [r["top_distance"] for r in una if r["top_distance"] is not None]
summary = {
    "questions": len(rows), "answerable": len(ans), "unanswerable": len(una), "k": K, "max_distance": MAX_DISTANCE,
    "tender_hit_at_k": mean([r["tender_hit"] for r in ans]), "chunk_hit_at_k": mean([r["chunk_hit"] for r in ans]),
    "answered_with_citation": mean([r["cited"] > 0 and not r["refused"] for r in ans]),
    "wrongly_refused": mean([r["refused"] for r in ans]),
    "unanswerable_refused": mean([r["refused"] for r in una]),
    "ragas": ragas_scores, "ragas_error": ragas_error,
    "top_distance_median": {"answerable": statistics.median(ans_dist) if ans_dist else None,
                            "unanswerable": statistics.median(una_dist) if una_dist else None},
    "models": {"answer": CHAT_MODEL, "judge": JUDGE, "embeddings": EMBED_MODEL}, "index": stats(),
}
os.makedirs("results", exist_ok=True)
json.dump({"summary": summary, "rows": [{k: v for k, v in r.items() if k != "contexts"} for r in rows]},
          open("results/qa_eval.json", "w"), indent=1)
print(json.dumps(summary, indent=1))
