"""Lambda entry point for the Bedrock Q&A agent: POST {"question": "...", "ocid": "optional"} to the function URL
(IAM-signed). Returns the answer with validated citations."""
import json

from tenderqa_bedrock.agent import ask


def handler(event, context):
    try:
        body = event.get("body") if isinstance(event, dict) and "body" in event else event
        req = json.loads(body) if isinstance(body, str) else (body or {})
        q = str(req.get("question", "")).strip()
        if not q or len(q) > 500:
            return {"statusCode": 400, "body": json.dumps({"error": "question is required (at most 500 characters)"})}
        r = ask(q, str(req.get("ocid", "")).strip())
        out = {k: r[k] for k in ("answer", "sources", "grounded", "refused", "tool_calls", "seconds")}
        return {"statusCode": 200, "headers": {"content-type": "application/json"}, "body": json.dumps(out, default=str)}
    except Exception as e:  # never leak internals to the caller
        print("error:", type(e).__name__, str(e)[:300])
        return {"statusCode": 500, "body": json.dumps({"error": "the agent could not answer; try again"})}
