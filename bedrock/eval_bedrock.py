"""Score the Bedrock version of Tender Q&A on the SAME test set as the Gemini/pgvector version (qa/eval/testset.jsonl).

1. Rebuild the same passages: the same tenders (same date range and order as qa/eval/fetch_tenders.py) chunked by the
   same code (qa/tenderqa/ingest.tender_chunks), with the same ids "<ocid>:<n>".
2. Embed them with Titan Text Embeddings V2 and load them into a fresh S3 Vectors index.
3. Retrieval, deterministic: is the right tender / the exact gold passage among the top 6?
4. Answers from the Strands agent: cited, refused, and whether every citation is a passage a tool returned.

Usage: python bedrock/eval_bedrock.py 2026-11-30 2026-12-04 45
"""
import json
import os
import statistics
import sys
import time

sys.path.insert(0, "qa")
sys.path.insert(0, "bedrock")
sys.path.insert(0, "qa/eval")
from fetch_tenders import fetch  # noqa: E402
from tenderqa.ingest import tender_chunks  # noqa: E402
from tenderqa_bedrock import vectors  # noqa: E402
from tenderqa_bedrock.agent import MODEL_ID, ask  # noqa: E402

a, b, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
PASSAGES = "build/passages.json"
items = [json.loads(l) for l in open("qa/eval/testset.jsonl")]
mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731

# ---- 1. same tenders, same order, same chunks ----
# The eTenders document download is slow (~40 min), so "--prepare" runs it on its own, before any AWS credentials
# are issued, and saves the passages. The scoring run then reads that file.
if "--prepare" in sys.argv or not os.path.exists(PASSAGES):
    import zlib  # noqa: E402
    tenders = fetch(a, b)
    tenders.sort(key=lambda t: zlib.crc32(str(t["ocid"]).encode()))
    tenders = [t for t in tenders if t.get("ocid") and t.get("documents")][:n]
    passages, with_text, pages = [], 0, 0
    for t in tenders:
        try:
            chunks, nd, npg = tender_chunks(t)
        except Exception as e:
            print(f"{t['ocid']}: could not read ({type(e).__name__})")
            continue
        pages += npg
        with_text += bool(chunks)
        for i, c in enumerate(chunks):
            passages.append({"id": f"{t['ocid']}:{i}", "text": c.page_content, **c.metadata})
        print(f"{t['ocid']}: {len(chunks)} passages", flush=True)
    os.makedirs("build", exist_ok=True)
    json.dump({"tenders": len(tenders), "with_text": with_text, "pages": pages, "passages": passages},
              open(PASSAGES, "w"), default=str)
    if "--prepare" in sys.argv:
        print(f"saved {len(passages)} passages from {len(tenders)} tenders to {PASSAGES}")
        sys.exit(0)
saved = json.load(open(PASSAGES))
passages, with_text, pages = saved["passages"], saved["with_text"], saved["pages"]
tenders = [None] * saved["tenders"]
gold = {it["gold_chunk"] for it in items if it["type"] == "answerable"}
reproduced = gold & {p["id"] for p in passages}
print(f"{len(tenders)} tenders, {with_text} with text, {len(passages)} passages; gold passages reproduced {len(reproduced)}/{len(gold)}")

# ---- 2. index ----
t0 = time.time()
vectors.recreate_index()
loaded = vectors.put_passages(passages)
index_seconds = round(time.time() - t0, 1)
print(f"indexed {loaded} passages in {index_seconds}s")
time.sleep(5)

# ---- 3 + 4. retrieval and answers ----
rows = []
for it in items:
    try:
        hits = vectors.search(it["question"])
    except Exception as e:
        print(it["id"], "search failed", type(e).__name__)
        hits = []
    ids, ocids = [h["chunk_id"] for h in hits], [h["ocid"] for h in hits]
    try:
        r = ask(it["question"])
    except Exception as e:
        r = {"answer": f"ERROR {type(e).__name__}: {str(e)[:200]}", "refused": False, "sources": [], "grounded": False,
             "invalid_citations": [], "tool_calls": [], "seconds": None, "usage": {}}
    row = {k: it[k] for k in ("id", "type", "question", "reference")}
    row.update({"answer": r["answer"], "refused": r["refused"], "cited": len(r["sources"]), "grounded": r["grounded"],
                "invalid_citations": r["invalid_citations"], "tool_calls": [c["tool"] for c in r["tool_calls"]],
                "seconds": r["seconds"], "usage": r["usage"], "top_distance": hits[0]["distance"] if hits else None})
    if it["type"] == "answerable":
        row["tender_hit"] = it["gold_ocid"] in ocids
        row["chunk_hit"] = it["gold_chunk"] in ids
        row["gold_reproduced"] = it["gold_chunk"] in reproduced
    rows.append(row)
    print(it["id"], "refused" if r["refused"] else f"cited={len(r['sources'])}", r["answer"][:90].replace("\n", " "), flush=True)

ans = [r for r in rows if r["type"] == "answerable"]
una = [r for r in rows if r["type"] == "unanswerable"]
fair = [r for r in ans if r["gold_reproduced"]]  # gold passage exists in this index (documents can change on eTenders)
secs = [r["seconds"] for r in rows if r["seconds"]]
tokens = {k: sum(int(r["usage"].get(k, 0) or 0) for r in rows) for k in ("inputTokens", "outputTokens")}
summary = {
    "questions": len(rows), "answerable": len(ans), "unanswerable": len(una), "k": vectors.K,
    "tenders": len(tenders), "tenders_with_text": with_text, "pages": pages, "passages": len(passages),
    "gold_passages_reproduced": f"{len(reproduced)}/{len(gold)}",
    "tender_hit_at_k": mean([r["tender_hit"] for r in ans]),
    "chunk_hit_at_k": mean([r["chunk_hit"] for r in ans]),
    "chunk_hit_at_k_where_gold_reproduced": mean([r["chunk_hit"] for r in fair]),
    "answered_with_citation": mean([r["cited"] > 0 and not r["refused"] for r in ans]),
    "wrongly_refused": mean([r["refused"] for r in ans]),
    "unanswerable_refused": mean([r["refused"] for r in una]),
    "all_citations_valid": mean([not r["invalid_citations"] for r in rows]),
    "grounded": mean([r["grounded"] for r in rows]),
    "median_seconds_per_answer": statistics.median(secs) if secs else None,
    "tokens": tokens, "index_seconds": index_seconds,
    "models": {"answer": MODEL_ID, "embeddings": vectors.EMBED_MODEL, "dimensions": vectors.DIM,
               "agent": "Strands Agents", "vector_store": "Amazon S3 Vectors"},
    "date_range": [a, b],
}
try:
    summary["gemini_pgvector_baseline"] = {k: v for k, v in json.load(open("results/qa_eval.json"))["summary"].items()
                                           if k in ("tender_hit_at_k", "chunk_hit_at_k", "answered_with_citation",
                                                    "wrongly_refused", "unanswerable_refused", "models")}
except Exception:
    pass
os.makedirs("results", exist_ok=True)
json.dump({"summary": summary, "rows": rows}, open("results/bedrock_qa_eval.json", "w"), indent=1, default=str)
print(json.dumps(summary, indent=1, default=str))
