"""AWS Lambda entry points for Tender Q&A.

ingest_handler: reads the last N days of tenders that the collector saved in DynamoDB, indexes their documents.
ask_handler:    function URL. POST {"question": "...", "ocid": "optional"} -> answer with cited pages.
"""
import json
import os
import time
from datetime import date, timedelta

from tenderqa import store
from tenderqa.ingest import ingest


def _tenders_from_dynamodb(days_back):
    import boto3
    from boto3.dynamodb.conditions import Key
    table = boto3.resource("dynamodb").Table(os.environ["TENDERS_TABLE"])
    out = []
    for i in range(days_back):
        d = (date.today() - timedelta(days=i)).isoformat()
        kw = {"KeyConditionExpression": Key("day").eq(d)}
        while True:
            r = table.query(**kw)
            out += r["Items"]
            if "LastEvaluatedKey" not in r:
                break
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    return out


def ingest_handler(event, context=None):
    event = event or {}
    tenders = _tenders_from_dynamodb(min(int(event.get("days_back", 1)), 14))
    started = time.time()
    # Lambda stops at 15 minutes; finish cleanly with a minute to spare. Remaining tenders go to the next run.
    left_ms = context.get_remaining_time_in_millis() if context else 840_000
    totals = ingest(tenders, max_tenders=int(event.get("max_tenders", 60)), deadline=started + left_ms / 1000 - 240)
    summary = {"candidates": len(tenders), **totals, "seconds": round(time.time() - started), "index": store.stats()}
    print(json.dumps(summary))
    return summary


def _resp(code, body):
    return {"statusCode": code, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


def ask_handler(event, context=None):
    method = (event.get("requestContext", {}).get("http", {}) or {}).get("method", "POST")
    if method == "GET":
        return _resp(200, {"ok": True, "index": store.stats()})
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return _resp(400, {"error": "Send JSON: {\"question\": \"...\", \"ocid\": \"optional\"}"})
    q = str(body.get("question", "")).strip()[:500]
    if len(q) < 5:
        return _resp(400, {"error": "Ask a question of at least 5 characters."})
    from tenderqa.graph import ask
    from tenderqa.models import DailyQuotaUsed
    try:
        r = ask(q, body.get("ocid") or None)
    except DailyQuotaUsed:
        return _resp(503, {"error": "Today's free AI quota is used up. Questions work again from 10:00 SAST."})
    except Exception as e:  # keep the reason visible to the dashboard instead of a bare 502
        print("ask failed:", repr(e)[:500])
        return _resp(502, {"error": "The question service hit an error. Try again in a minute.", "detail": type(e).__name__})
    r.pop("contexts", None)
    r["note"] = "Answers come only from the tender documents; check the cited page before you bid."
    return _resp(200, r)
