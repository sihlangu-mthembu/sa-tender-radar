"""Rebuild the benchmark passages inside AWS and save them to S3.

GitHub's runners could not reach the eTenders API (every TLS handshake was cut off), while AWS can: the Tender Radar
collectors already read it from Lambda. So this function does the slow, network-bound part of the benchmark: the same
tenders, in the same order, read by the same code (qa/tenderqa/ingest.tender_chunks) as the Gemini/pgvector run.
Tenders are read in parallel; each one is already capped at ~2 minutes by tender_chunks.

Event: {"a": "2026-11-30", "b": "2026-12-04", "n": 45, "bucket": "...", "key": "prep/passages.json"}
"""
import json
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import boto3

from fetch_tenders import fetch
from tenderqa.ingest import tender_chunks


def handler(event, context):
    t0 = time.time()
    a, b, n = event["a"], event["b"], int(event["n"])
    tenders = fetch(a, b)
    tenders.sort(key=lambda t: zlib.crc32(str(t["ocid"]).encode()))
    tenders = [t for t in tenders if t.get("ocid") and t.get("documents")][:n]
    listed = round(time.time() - t0, 1)

    def read(t):
        try:
            return tender_chunks(t)
        except Exception as e:  # one broken document server must not sink the run
            print(f"{t['ocid']}: could not read ({type(e).__name__})")
            return [], 0, 0

    with ThreadPoolExecutor(max_workers=15) as pool:
        results = list(pool.map(read, tenders))  # map keeps the original order

    passages, with_text, pages = [], 0, 0
    for t, (chunks, _docs, npg) in zip(tenders, results):
        pages += npg
        with_text += bool(chunks)
        for i, c in enumerate(chunks):
            passages.append({"id": f"{t['ocid']}:{i}", "text": c.page_content, **c.metadata})
    out = {"tenders": len(tenders), "with_text": with_text, "pages": pages, "passages": passages,
           "list_seconds": listed, "seconds": round(time.time() - t0, 1)}
    boto3.client("s3").put_object(Bucket=event["bucket"], Key=event["key"], Body=json.dumps(out, default=str).encode())
    summary = {k: v for k, v in out.items() if k != "passages"}
    summary["passages"] = len(passages)
    print(json.dumps(summary))
    return summary
