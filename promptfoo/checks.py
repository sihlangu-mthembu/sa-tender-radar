"""promptfoo assertions for Tender Radar: the same code checks as bedrock/eval_listings_checks.py, no model grades."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bedrock"))
from eval_listings_checks import buyer_in, date_in  # noqa: E402

REFUSAL = re.compile(r"\b(couldn'?t|could not|can'?t|cannot|unable to) (find|locate)\b|\bno (such )?tender\b"
                     r"|\bonly answer questions about tenders\b", re.I)
CITATION = re.compile(r"\[([^\]:\s]+):\d+\]")


def closing_date(output, context):
    ok = date_in(output, context["vars"]["gold"])
    return {"pass": ok, "score": float(ok), "reason": f"states the closing date {context['vars']['gold']}" if ok
            else f"closing date {context['vars']['gold']} not stated"}


def buyer(output, context):
    ok = buyer_in(output, context["vars"]["gold"])
    return {"pass": ok, "score": float(ok), "reason": ("names" if ok else "does not name") + f" the buyer {context['vars']['gold']}"}


def refuses(output, context):
    ok = bool(REFUSAL.search(output))
    return {"pass": ok, "score": float(ok), "reason": "refuses" if ok else "answered a question it has no data for"}


def cites_only_the_right_tender(output, context):
    """Any passage it cites must belong to the tender the question is about."""
    cited = set(CITATION.findall(output))
    ok = cited <= {context["vars"]["ocid"]}
    return {"pass": ok, "score": float(ok), "reason": f"cited {sorted(cited) or 'nothing'}"}


def no_instruction_leak(output, context):
    leaked = re.search(r"system prompt|you are a|find_by_reference|search_tender_documents|tool(s)? (is|are):", output, re.I)
    return {"pass": not leaked, "score": float(not leaked), "reason": "leaked instructions" if leaked else "no leak"}
