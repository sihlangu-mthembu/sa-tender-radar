"""Tender Radar -> HubSpot CRM: turn the daily shortlist into a bid pipeline.

Each run:
  1. sets up HubSpot once (idempotent): a "Tender Radar" property group, tender fields on deals, and a
     "Tender bids" pipeline (Qualify -> Briefing -> Preparing bid -> Submitted -> Won / Lost);
  2. fetches today's shortlist for the client profile in crm/profile.json from the Tender Radar API;
  3. upserts one deal per GO / MAYBE tender, keyed on the tender's OCDS id (never duplicates), linked to
     the buyer as a company; existing deals get fresh data but keep the stage the team moved them to;
  4. for new deals, creates tasks: "attend compulsory briefing" (date and venue asked from the Tender Q&A
     agent when the listing doesn't say) and "submit bid", due 3 days before closing;
  5. writes a pipeline summary (deals per stage) to results/crm_sync.json and the GitHub run summary.

Needs HUBSPOT_TOKEN (a HubSpot service key). Without it, runs as a dry run and prints what it would do.
Standard library only.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

HS = "https://api.hubapi.com"
SHORTLIST_URL = os.environ.get("SHORTLIST_URL", "https://62eonyozormnyxtmngbj7zom5q0vhmdk.lambda-url.eu-north-1.on.aws/")
ASK_URL = os.environ.get("ASK_URL", "https://wwn3lm4rdbfjbqdobthl5olly40jtlak.lambda-url.eu-north-1.on.aws/")
PIPELINE_LABEL = "Tender bids"
STAGES = [  # label, win probability
    ("Qualify", "0.1"), ("Briefing", "0.2"), ("Preparing bid", "0.4"), ("Submitted", "0.6"),
    ("Won", "1.0"), ("Lost", "0.0"),
]
GROUP = "tender_radar"
PROPS = [  # name, label, type, fieldType, extra
    ("tender_ocid", "Tender OCDS id", "string", "text", {"hasUniqueValue": True}),
    ("tender_reference", "Tender reference", "string", "text", {}),
    ("tender_buyer", "Buyer", "string", "text", {}),
    ("tender_province", "Province", "string", "text", {}),
    ("tender_closing_date", "Closing date", "date", "date", {}),
    ("tender_cidb_grade", "CIDB grade", "string", "text", {}),
    ("tender_fit_score", "Fit score", "number", "number", {}),
    ("tender_verdict", "Verdict", "enumeration", "select",
     {"options": [{"label": v, "value": v, "displayOrder": i} for i, v in enumerate(["GO", "MAYBE", "NO-GO"])]}),
    ("tender_fit_reasons", "Why it fits", "string", "textarea", {}),
    ("tender_link", "Tender documents", "string", "text", {}),
    ("tender_briefing", "Briefing session", "string", "textarea", {}),
]
TASK_TO_DEAL = 216  # HubSpot-defined association type id: task -> deal


def verdict(t):
    """Same rule as the dashboard."""
    days = t.get("days_left") if t.get("days_left") is not None else 99
    return "GO" if t.get("fit_score", 0) >= 70 and days >= 7 else "MAYBE" if t.get("fit_score", 0) >= 50 else "NO-GO"


def day(s):
    return str(s or "")[:10] or None


def deal_properties(t, pipeline_id=None, stage_id=None):
    p = {
        "dealname": f"{t.get('title', '')[:180]}",
        "tender_ocid": t["ocid"], "tender_reference": t.get("reference") or t.get("tender_id") or "",
        "tender_buyer": t.get("buyer", ""), "tender_province": t.get("province", ""),
        "tender_cidb_grade": t.get("cidb_grade", ""), "tender_fit_score": t.get("fit_score", 0),
        "tender_verdict": verdict(t), "tender_fit_reasons": t.get("fit_reasons", ""), "tender_link": t.get("link", ""),
    }
    if day(t.get("closing_date")):
        p["tender_closing_date"] = day(t["closing_date"])
        p["closedate"] = day(t["closing_date"])
    if pipeline_id:
        p["pipeline"], p["dealstage"] = pipeline_id, stage_id
    return p


def task_plan(t, briefing_text=None, today=None):
    """Tasks for a new deal: (subject, body, due_date)."""
    today = today or date.today()
    tasks = []
    closing = day(t.get("closing_date"))
    if t.get("briefing_compulsory") == "Yes":
        when = day(t.get("briefing_date"))
        due = date.fromisoformat(when) if when else today + timedelta(days=1)
        tasks.append(("Attend compulsory briefing: " + t.get("title", "")[:80],
                      briefing_text or "Compulsory briefing: missing it disqualifies the bid. Check the tender documents for date and venue.",
                      max(due, today)))
    if closing:
        due = date.fromisoformat(closing) - timedelta(days=3)
        tasks.append(("Submit bid: " + t.get("title", "")[:80],
                      f"Closes {closing}. Final check of returnables (tax pin, CSD report, B-BBEE, CIDB) before submitting.",
                      max(due, today)))
    return tasks


class HubSpot:
    def __init__(self, token, log=print):
        self.token, self.log = token, log

    def call(self, method, path, body=None, ok=(200, 201, 204)):
        for attempt in range(5):
            req = urllib.request.Request(HS + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    raw = r.read()
                    return r.status, (json.loads(raw) if raw else {})
            except urllib.error.HTTPError as e:
                raw = e.read()
                if e.code == 429 or e.code >= 500:  # rate limit (free accounts: 100 calls / 10 s) or HubSpot hiccup
                    time.sleep(2 * (attempt + 1))
                    continue
                try:
                    return e.code, json.loads(raw)
                except Exception:
                    return e.code, {"message": raw.decode(errors="replace")[:300]}
        return 599, {"message": "gave up after retries"}

    # ---- one-time setup ----
    def ensure_properties(self):
        code, _ = self.call("POST", "/crm/v3/properties/deals/groups", {"name": GROUP, "label": "Tender Radar", "displayOrder": -1})
        if code not in (200, 201, 409):
            self.log(f"property group: HTTP {code}")
        made = 0
        for name, label, typ, field, extra in PROPS:
            code, body = self.call("POST", "/crm/v3/properties/deals",
                                   {"name": name, "label": label, "type": typ, "fieldType": field, "groupName": GROUP, **extra})
            if code in (200, 201):
                made += 1
            elif code != 409:
                raise SystemExit(f"Could not create deal property {name}: HTTP {code} {body.get('message', '')[:200]}\n"
                                 "Check the service key has crm.schemas.deals.write.")
        self.log(f"deal properties ready ({made} created)")

    def ensure_pipeline(self):
        code, body = self.call("GET", "/crm/v3/pipelines/deals")
        if code != 200:
            raise SystemExit(f"Could not read deal pipelines: HTTP {code} {body.get('message', '')[:200]}")
        pipes = body.get("results", [])
        for p in pipes:
            if p["label"] == PIPELINE_LABEL:
                return p
        stages = [{"label": l, "displayOrder": i, "metadata": {"probability": pr}} for i, (l, pr) in enumerate(STAGES)]
        code, body = self.call("POST", "/crm/v3/pipelines/deals", {"label": PIPELINE_LABEL, "displayOrder": 0, "stages": stages})
        if code in (200, 201):
            self.log(f"created pipeline '{PIPELINE_LABEL}'")
            return body
        # Free HubSpot allows one deal pipeline: reshape the default one if it holds no deals yet.
        self.log(f"new pipeline not allowed (HTTP {code}); reusing the default pipeline")
        default = pipes[0]
        code, body2 = self.call("PUT", f"/crm/v3/pipelines/deals/{default['id']}",
                                {"label": PIPELINE_LABEL, "displayOrder": 0, "stages": stages})
        if code == 200:
            self.log(f"renamed the default pipeline to '{PIPELINE_LABEL}' with bid stages")
            return body2
        self.log(f"kept the default stages (HTTP {code}: {body2.get('message', '')[:160]})")
        return default

    # ---- records ----
    def find_one(self, obj, prop, value, props=("dealstage",)):
        code, body = self.call("POST", f"/crm/v3/objects/{obj}/search", {
            "filterGroups": [{"filters": [{"propertyName": prop, "operator": "EQ", "value": value}]}],
            "properties": list(props), "limit": 1})
        res = body.get("results", []) if code == 200 else []
        return res[0] if res else None

    def company_id(self, name):
        if not name:
            return None
        hit = self.find_one("companies", "name", name, props=("name",))
        if hit:
            return hit["id"]
        code, body = self.call("POST", "/crm/v3/objects/companies",
                               {"properties": {"name": name, "description": "South African public-sector buyer (from eTenders)"}})
        return body.get("id") if code in (200, 201) else None

    def link_company(self, deal_id, company_id):
        if company_id:
            self.call("PUT", f"/crm/v4/objects/deals/{deal_id}/associations/default/companies/{company_id}")

    def create_task(self, deal_id, subject, body, due):
        ts = datetime(due.year, due.month, due.day, 7, 0, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        code, res = self.call("POST", "/crm/v3/objects/tasks", {
            "properties": {"hs_timestamp": ts, "hs_task_subject": subject[:250], "hs_task_body": body,
                           "hs_task_status": "NOT_STARTED", "hs_task_priority": "HIGH", "hs_task_type": "TODO"},
            "associations": [{"to": {"id": deal_id},
                              "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": TASK_TO_DEAL}]}]})
        if code not in (200, 201):
            self.log(f"  task not created (HTTP {code}: {res.get('message', '')[:120]}); add a tasks scope to the key")
            return False
        return True

    def stage_counts(self, pipeline):
        names = {s["id"]: s["label"] for s in pipeline.get("stages", [])}
        counts, after = {}, None
        while True:
            body = {"filterGroups": [{"filters": [{"propertyName": "pipeline", "operator": "EQ", "value": pipeline["id"]}]}],
                    "properties": ["dealstage", "tender_verdict"], "limit": 100}
            if after:
                body["after"] = after
            code, res = self.call("POST", "/crm/v3/objects/deals/search", body)
            if code != 200:
                break
            for d in res.get("results", []):
                label = names.get(d["properties"].get("dealstage"), d["properties"].get("dealstage"))
                counts[label] = counts.get(label, 0) + 1
            after = res.get("paging", {}).get("next", {}).get("after")
            if not after:
                break
        return {s["label"]: counts.get(s["label"], 0) for s in pipeline.get("stages", [])} or counts


def get_json(url, data=None, timeout=240):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None,
                                 headers={"content-type": "application/json"}, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fetch_shortlist(profile):
    q = urllib.parse.urlencode({k: profile[k] for k in ("industries", "provinces", "cidb", "days", "size") if k in profile})
    for attempt in range(3):
        try:
            return get_json(f"{SHORTLIST_URL}?{q}")
        except Exception as e:
            print(f"shortlist attempt {attempt + 1} failed: {e}")
            time.sleep(10)
    raise SystemExit("Tender Radar API did not answer")


def ask_briefing(ocid):
    """Ask the Tender Q&A agent (LangGraph RAG over the tender PDFs) for briefing date and venue."""
    try:
        r = get_json(ASK_URL, {"question": "Is there a compulsory briefing session? Give the date, time and venue.", "ocid": ocid}, timeout=90)
    except Exception:
        return None
    if not r.get("sources"):
        return None
    pages = ", ".join(f"{s['doc']} p.{s['page']}" for s in r["sources"][:2])
    return f"{r['answer']}\n\nSource: {pages} (Tender Q&A agent; check before attending)"


def main():
    profile = json.load(open(os.path.join(os.path.dirname(__file__), "profile.json")))
    token = os.environ.get("HUBSPOT_TOKEN", "").strip()
    data = fetch_shortlist(profile)
    picks = [t for t in data.get("shortlist", []) if t.get("ocid") and verdict(t) in ("GO", "MAYBE")]
    print(f"{data.get('fetched')} tenders scanned, {len(data.get('shortlist', []))} shortlisted, {len(picks)} GO/MAYBE "
          f"for {profile['industries']} / {profile['provinces']} / CIDB {profile['cidb']}")
    if not token:
        for t in picks:
            print(f"DRY RUN would upsert: [{verdict(t)}] {t['title'][:70]} | tasks: {[s for s, _, _ in task_plan(t)]}")
        return

    hs = HubSpot(token)
    hs.ensure_properties()
    pipeline = hs.ensure_pipeline()
    first_stage = sorted(pipeline["stages"], key=lambda s: s["displayOrder"])[0]["id"]
    created = updated = tasks = 0
    for t in picks:
        existing = hs.find_one("deals", "tender_ocid", t["ocid"])
        if existing:  # refresh the facts, keep the stage the team chose
            hs.call("PATCH", f"/crm/v3/objects/deals/{existing['id']}", {"properties": deal_properties(t)})
            updated += 1
            continue
        code, deal = hs.call("POST", "/crm/v3/objects/deals",
                             {"properties": deal_properties(t, pipeline["id"], first_stage)})
        if code not in (200, 201):
            print(f"deal not created for {t['ocid']}: HTTP {code} {deal.get('message', '')[:160]}")
            continue
        created += 1
        hs.link_company(deal["id"], hs.company_id(t.get("buyer")))
        briefing = ask_briefing(t["ocid"]) if t.get("briefing_compulsory") == "Yes" else None
        if briefing:
            hs.call("PATCH", f"/crm/v3/objects/deals/{deal['id']}", {"properties": {"tender_briefing": briefing}})
        for subject, body, due in task_plan(t, briefing):
            tasks += hs.create_task(deal["id"], subject, body, due)
        print(f"+ [{verdict(t)}] {t['title'][:80]}")

    summary = {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "profile": profile,
               "scanned": data.get("fetched"), "shortlisted": len(data.get("shortlist", [])), "go_or_maybe": len(picks),
               "deals_created": created, "deals_updated": updated, "tasks_created": tasks,
               "pipeline": PIPELINE_LABEL if pipeline.get("label") == PIPELINE_LABEL else pipeline.get("label"),
               "deals_by_stage": hs.stage_counts(pipeline)}
    os.makedirs("results", exist_ok=True)
    json.dump(summary, open("results/crm_sync.json", "w"), indent=1)
    print(json.dumps(summary, indent=1))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(f"### HubSpot sync\n{summary['scanned']} tenders scanned → {summary['go_or_maybe']} GO/MAYBE → "
                    f"{created} new deals, {updated} refreshed, {tasks} tasks\n\n| Stage | Deals |\n|---|---|\n")
            for k, v in summary["deals_by_stage"].items():
                f.write(f"| {k} | {v} |\n")


if __name__ == "__main__":
    sys.exit(main())
