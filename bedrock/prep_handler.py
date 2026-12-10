"""Rebuild the benchmark passages inside AWS and save them to S3.

GitHub's runners could not reach the eTenders API (every TLS handshake was cut off), while AWS can: the Tender Radar
collectors already read it from Lambda. So this function does the slow, network-bound part of the benchmark: the same
tenders, in the same order, read by the same code (qa/tenderqa/ingest.tender_chunks) as the Gemini/pgvector run.

Lambda stops at 15 minutes, so both halves run in parallel: the release pages (day x page) and the tenders' documents
(each tender is already capped at ~2 minutes by tender_chunks). Progress is printed to the function's log.

Event: {"a": "2026-11-30", "b": "2026-12-04", "n": 45, "bucket": "...", "key": "prep/passages.json"}
"""
import json
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import boto3

from fetch_tenders import API, _get
from tenderqa.ingest import tender_chunks


def _tender(x):
    """Same fields as qa/eval/fetch_tenders.fetch."""
    t = x.get("tender", {}) or {}
    return {"ocid": x.get("ocid"), "title": t.get("title") or t.get("description", "")[:120],
            "reference": t.get("id", ""), "buyer": (x.get("buyer") or {}).get("name", ""),
            "closing_date": (t.get("tenderPeriod") or {}).get("endDate", ""), "province": t.get("province", ""),
            "documents": [{"title": d.get("title", ""), "url": d.get("url", "")} for d in t.get("documents") or []]}


def fetch_parallel(a, b, pages=20):
    """fetch_tenders.fetch, but all (day, page) requests at once. Pages after a day's first short page are ignored,
    exactly as fetch stops there, so the result is the same set of tenders."""
    days, d = [], date.fromisoformat(a)
    while d <= date.fromisoformat(b):
        days.append(d.isoformat())
        d += timedelta(days=1)
    jobs = [(day, p) for day in days for p in range(1, pages + 1)]
    with ThreadPoolExecutor(max_workers=20) as pool:
        got = dict(zip(jobs, pool.map(lambda j: _get(API.format(p=j[1], a=j[0], b=j[0])), jobs)))
    out, skipped = [], 0
    for day in days:
        for p in range(1, pages + 1):
            rel = got[(day, p)]
            if rel is None:
                skipped += 1
                continue
            out.extend(_tender(x) for x in rel)
            if len(rel) < 50:
                break
    print(f"skipped pages: {skipped}", flush=True)
    return list({t["ocid"]: t for t in out if t["ocid"]}.values())


def handler(event, context):
    t0 = time.time()
    a, b, n = event["a"], event["b"], int(event["n"])
    tenders = fetch_parallel(a, b)
    print(f"listed {len(tenders)} tenders in {time.time() - t0:.0f}s", flush=True)
    tenders.sort(key=lambda t: zlib.crc32(str(t["ocid"]).encode()))
    tenders = [t for t in tenders if t.get("ocid") and t.get("documents")][:n]
    listed = round(time.time() - t0, 1)

    def read(t):
        try:
            r = tender_chunks(t)
        except Exception as e:  # one broken document server must not sink the run
            print(f"{t['ocid']}: could not read ({type(e).__name__})", flush=True)
            return [], 0, 0
        print(f"{t['ocid']}: {len(r[0])} passages", flush=True)
        return r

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
    print(json.dumps(summary), flush=True)
    return summary
