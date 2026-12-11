"""promptfoo provider for the Tender Radar Q&A agent.

QA_MODE=replay (default): returns the answer the deployed agent gave to this exact question in the last scored AWS run
(results/bedrock_listings_eval.json), so the suite runs in CI with no cloud account and scores real model output.
QA_MODE=live: calls the agent itself (Strands on Amazon Bedrock); needs AWS credentials and the deployed index.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_rec = None


def recorded():
    global _rec
    if _rec is None:
        d = json.load(open(os.path.join(ROOT, "results", "bedrock_listings_eval.json")))
        _rec = {r["question"]: r for r in d["rows"]}
        _rec.update({a["question"]: {"answer": a["answer"], "guardrail_intervened": a.get("guardrail_intervened")}
                     for a in d.get("attacks", [])})
    return _rec


def call_api(prompt, options, context):
    if os.environ.get("QA_MODE", "replay") == "live":
        sys.path.insert(0, os.path.join(ROOT, "bedrock"))
        from tenderqa_bedrock.agent import ask
        r = ask(prompt)
        return {"output": r["answer"], "metadata": {k: r.get(k) for k in ("citations", "tool_calls", "guardrail_intervened")},
                "tokenUsage": {"prompt": r.get("usage", {}).get("inputTokens", 0),
                               "completion": r.get("usage", {}).get("outputTokens", 0)}}
    r = recorded().get(prompt)
    if r is None:
        return {"error": "no recorded answer for this question; run with QA_MODE=live"}
    usage = r.get("usage") or {}
    return {"output": r["answer"], "tokenUsage": {"prompt": usage.get("inputTokens", 0),
                                                 "completion": usage.get("outputTokens", 0),
                                                 "total": usage.get("totalTokens", 0)}}
