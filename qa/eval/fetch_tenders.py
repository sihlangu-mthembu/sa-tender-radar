"""Fetch tenders for a fixed date range straight from the eTenders OCDS API (for repeatable evaluation)
and index their documents.  Usage: python qa/eval/fetch_tenders.py 2026-11-30 2026-12-04 80"""
import json
import sys
import urllib.request
import zlib

sys.path.insert(0, "qa")
from tenderqa.ingest import ingest  # noqa: E402

API = "https://ocds-api.etenders.gov.za/api/OCDSReleases?PageNumber={p}&PageSize=50&dateFrom={a}&dateTo={b}"


def fetch(a, b, pages=20):
    out = []
    for p in range(1, pages + 1):
        with urllib.request.urlopen(API.format(p=p, a=a, b=b), timeout=90) as r:
            rel = json.load(r).get("releases", [])
        for x in rel:
            t = x.get("tender", {}) or {}
            out.append({"ocid": x.get("ocid"), "title": t.get("title") or t.get("description", "")[:120],
                        "reference": t.get("id", ""), "buyer": (x.get("buyer") or {}).get("name", ""),
                        "closing_date": (t.get("tenderPeriod") or {}).get("endDate", ""), "province": t.get("province", ""),
                        "documents": [{"title": d.get("title", ""), "url": d.get("url", "")} for d in t.get("documents") or []]})
        if len(rel) < 50:
            break
    return out


if __name__ == "__main__":
    a, b, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
    tenders = fetch(a, b)
    # Spread across days and buyers rather than taking the first page only.
    tenders.sort(key=lambda t: zlib.crc32(str(t["ocid"]).encode()))
    print(f"{len(tenders)} tenders published {a}..{b}; indexing up to {n}")
    print(json.dumps(ingest(tenders, max_tenders=n)))
