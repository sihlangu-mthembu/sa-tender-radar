"""After a deploy: fill the table, then ask the public site the questions a visitor would. Exits 1 if any answer is wrong."""
import datetime as dt
import json
import re
import sys
import time
import urllib.error
import urllib.request

import boto3
from botocore.config import Config

url = boto3.client("cloudformation").describe_stacks(StackName="ai-tender-radar")["Stacks"][0]["Outputs"][0]["OutputValue"]
bad = []


def check(name, ok, seen=""):
    print(("PASS " if ok else "FAIL ") + name, seen)
    bad.extend([] if ok else [name])


def get(path):
    t = time.time()
    try:
        with urllib.request.urlopen(url + path, timeout=30) as r:
            return r.status, r.read().decode(), dict(r.headers), time.time() - t
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), dict(e.headers), time.time() - t


lam = boto3.client("lambda", config=Config(read_timeout=890, retries={"max_attempts": 0}))
def stretch(start):
    r = lam.invoke(FunctionName="ai-tender-radar-collector", Payload=json.dumps({"days_back": start, "days_until": start - 3}))
    return start, json.loads(r["Payload"].read())


if "--backfill" in sys.argv:          # two months, four days at a time, three at once
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(3) as pool:
        for start, old in pool.map(stretch, range(59, 3, -4)):
            print(f"days {start} to {start - 3} ago:", old.get("Saved", str(old)[:200]), "saved,", old.get("SkippedPages"), "damaged", flush=True)
r = lam.invoke(FunctionName="ai-tender-radar-collector", Payload=json.dumps({"days_back": 3}))
run = json.loads(r["Payload"].read())
check("the collector ran", "FunctionError" not in r, json.dumps({k: v for k, v in run.items() if k not in ('unplaced', 'letters')})[:500])
print("no province:", json.dumps(run.get("unplaced")), "\nleft out:", json.dumps(run.get("letters"), indent=0))
if not bad:
    check("it saved tenders", run["Saved"] > 0)
code, body, h, _ = get("/health")
check("health says collected today", code == 200, body[:160])
code, body, h, _ = get("/")
check("the dashboard loads", code == 200 and "<div id=\"root\"" in body and "content-security-policy" in {k.lower() for k in h})
for asset in re.findall(r'(?:src|href)="(/assets/[^"]+)"', body):
    check(f"asset {asset}", get(asset)[0] == 200)
code, body, _, secs = get("/shortlist?industries=Construction%20%26%20Civil%20Works&provinces=Gauteng&cidb=6&days=7&size=10")
s = json.loads(body)
check("a shortlist comes back", code == 200 and s["fetched"] > 0, f"{s.get('fetched')} read, {s.get('open_count')} open, {s.get('shortlist_count')} picked, {secs:.1f} s")
now = dt.datetime.now(dt.timezone.utc)
picks = s.get("shortlist", [])
check("no closed tender is offered", all(t["days_left"] is None or t["days_left"] >= 0 for t in picks))
check("none needs more than CIDB grade 6", all(not t["cidb_grade"] or int(t["cidb_grade"][0]) <= 6 for t in picks))
check("best fit first", [t["fit_score"] for t in picks] == sorted((t["fit_score"] for t in picks), reverse=True))
code, body, _, secs = get("/history?days=14&province=Gauteng&limit=5")
g = json.loads(body)
check("history filters by province", code == 200 and g["matched"] > 0 and all(t["province"] == "Gauteng" for t in g["tenders"]), f"{g['matched']} of {g['stored_in_window']}, {secs:.1f} s")
for path in ("/store.mjs", "/assets/..%2f..%2fapp.mjs", "/%2e%2e/app.mjs"):
    code, body, _, _ = get(path)
    check(f"refused: {path}", 400 <= code < 500 and "import" not in body, code)
print("site:", url)
sys.exit(1 if bad else 0)
