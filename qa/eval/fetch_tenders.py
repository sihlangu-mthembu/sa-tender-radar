"""Fetch tenders for a fixed date range straight from the eTenders OCDS API (for repeatable evaluation)
and index their documents.  Usage: python qa/eval/fetch_tenders.py 2026-11-30 2026-12-04 80"""
import json
import time
from datetime import date, timedelta
import sys
import urllib.request
import zlib

sys.path.insert(0, "qa")
from tenderqa.ingest import ingest  # noqa: E402

API = "https://ocds-api.etenders.gov.za/api/OCDSReleases?PageNumber={p}&PageSize=50&dateFrom={a}&dateTo={b}"


def _get(url):
    for attempt in range(5):  # the eTenders API returns intermittent 500s
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                return json.load(r).get("releases", [])
        except Exception as e:
            print(f"retry {attempt + 1}: {e}")
            time.sleep(5 * (attempt + 1))
    return None


def fetch(a, b, pages=20):
    out, skipped = [], 0
    d, end = date.fromisoformat(a), date.fromisoformat(b)
    while d <= end:
        for p in range(1, pages + 1):
            rel = _get(API.format(p=p, a=d.isoformat(), b=d.isoformat()))
            if rel is None:
                skipped += 1
                continue
            for x in rel:
                t = x.get("tender", {}) or {}
                out.append({"ocid": x.get("ocid"), "title": t.get("title") or t.get("description", "")[:120],
                            "reference": t.get("id", ""), "buyer": (x.get("buyer") or {}).get("name", ""),
                            "closing_date": (t.get("tenderPeriod") or {}).get("endDate", ""), "province": t.get("province", ""),
                            "documents": [{"title": d2.get("title", ""), "url": d2.get("url", "")} for d2 in t.get("documents") or []]})
            if len(rel) < 50:
                break
        d += timedelta(days=1)
    print(f"skipped pages: {skipped}")
    return list({t["ocid"]: t for t in out if t["ocid"]}.values())


if __name__ == "__main__":
    a, b, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
    tenders = fetch(a, b)
    # Spread across days and buyers rather than taking the first page only.
    tenders.sort(key=lambda t: zlib.crc32(str(t["ocid"]).encode()))
    print(f"{len(tenders)} tenders published {a}..{b}; indexing up to {n}")
    print(json.dumps(ingest(tenders, max_tenders=n, open_only=False)))
