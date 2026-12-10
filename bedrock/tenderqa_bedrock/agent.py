"""Tender Q&A as a Strands agent on Amazon Bedrock.

The model (Amazon Nova Lite) decides which tools to call; plain code then checks the answer:
every citation must be a passage a tool actually returned in this conversation, or the answer is marked ungrounded.

Tools
  search_tender_documents  semantic search over tender PDFs (S3 Vectors), optionally within one tender
  get_tender               the listing facts Tender Radar saved for one tender (DynamoDB)
  buyer_history            what one buyer has published recently (DynamoDB)
"""
import os
import re
import time

import boto3
from strands import Agent, tool
from strands.models import BedrockModel

from . import vectors

MODEL_ID = os.environ.get("MODEL_ID", "eu.amazon.nova-lite-v1:0")
TENDERS_TABLE = os.environ.get("TENDERS_TABLE", "tender-radar-tenders")
TENDERS_REGION = os.environ.get("TENDERS_REGION", "eu-north-1")
MAX_TOOL_CALLS = int(os.environ.get("QA_MAX_TOOL_CALLS", "6"))  # one test question looped 83 searches (3.5M tokens)
LIMIT_MSG = "Tool limit reached. Answer now from what you already have, or reply with the not-found sentence."
NOT_FOUND = "I couldn't find that in the tender documents I've read."
REFUSAL = re.compile(r"\b(couldn'?t|could not|can'?t|cannot|unable to) (find|locate)\b|\bno (such )?tender\b", re.I)
CITE = re.compile(r"\[([^\[\]\s]+:\d+)\]")

SYSTEM = f"""You help a South African supplier decide whether and how to bid on public tenders.
Use the tools to find facts; answer ONLY from what the tools return.
- Cite every fact with the passage id shown in square brackets before that passage, copied exactly.
  Never write a passage id you were not shown.
- Passages are tender listings (title, reference, buyer, closing date) and pages of tender documents.
- Give dates, amounts, CIDB grades and document names exactly as written.
- If the passages are about a different tender than the one asked about, or do not contain the answer,
  reply exactly: "{NOT_FOUND}"
- Be brief: at most 4 sentences or 5 bullet points."""


def _table():
    return boto3.resource("dynamodb", region_name=TENDERS_REGION).Table(TENDERS_TABLE)


def _scan(field, value, limit=20):
    from boto3.dynamodb.conditions import Attr
    cond = Attr(field).eq(value) if field == "ocid" else Attr(field).contains(value)
    items, kw = [], {"FilterExpression": cond}
    while len(items) < limit:
        page = _table().scan(**kw)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            break
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return items[:limit]


def ask(question: str, ocid: str = "") -> dict:
    """Answer one question. Returns answer, sources (validated citations), retrieved passages, tool calls, grounded."""
    seen, calls = {}, []

    @tool
    def search_tender_documents(query: str, tender_ocid: str = "") -> str:
        """Search tender listings and tender document passages. Pass tender_ocid to search only one tender.

        Args:
            query: what to look for, in plain words
            tender_ocid: optional OCDS id of one tender, only if the user or a passage gave it
        """
        hits = [h for h in vectors.search(query, tender_ocid or ocid) if h["distance"] <= vectors.MAX_DISTANCE]
        calls.append({"tool": "search_tender_documents", "query": query, "hits": len(hits)})
        if len(calls) > MAX_TOOL_CALLS:
            return LIMIT_MSG
        for h in hits:
            seen[h["chunk_id"]] = h
        if not hits:
            return "No relevant passages."
        return "\n\n".join(f"[{h['chunk_id']}] ({h.get('doc','')}, page {h.get('page')})\n{h.get('text','')}" for h in hits)

    @tool
    def get_tender(tender_ocid: str) -> str:
        """Listing facts saved for one tender: title, buyer, closing date, briefing, CIDB grade, value band.

        Args:
            tender_ocid: OCDS id of the tender
        """
        calls.append({"tool": "get_tender", "ocid": tender_ocid})
        if len(calls) > MAX_TOOL_CALLS:
            return LIMIT_MSG
        items = _scan("ocid", tender_ocid, limit=1)
        if not items:
            return "No listing saved for that tender."
        keep = ("title", "buyer", "reference", "closing_date", "briefing_compulsory", "briefing_date", "briefing_venue",
                "cidb_grade", "value_band", "province", "procurement_category")
        return "\n".join(f"{k}: {items[0][k]}" for k in keep if k in items[0])

    @tool
    def find_by_reference(reference: str) -> str:
        """Exact lookup of a tender by its bid/reference number (e.g. RFQ-123/2026). Use this for any question that
        quotes a reference number: the passage search does not match codes reliably.

        Args:
            reference: the reference number as the user wrote it
        """
        calls.append({"tool": "find_by_reference", "reference": reference})
        if len(calls) > MAX_TOOL_CALLS:
            return LIMIT_MSG
        want = re.sub(r"\s+", "", reference).lower()
        items = [i for i in _scan("reference", reference.strip(), limit=10)
                 if re.sub(r"\s+", "", str(i.get("reference", ""))).lower() == want]
        if not items:
            return "No saved tender has that reference."
        out = []
        for i in items[:3]:
            cid = f"{i.get('ocid', '')}:0"
            seen.setdefault(cid, {"chunk_id": cid, "ocid": i.get("ocid", ""), "doc": "eTenders listing", "page": 0,
                                  "url": i.get("source_url", "")})
            out.append(f"[{cid}] Tender: {i.get('title', '')} | Ref: {i.get('reference', '')} | Buyer: {i.get('buyer', '')} | "
                       f"Closing date: {i.get('closing_date', '')}")
        return "\n".join(out)

    @tool
    def buyer_history(buyer: str) -> str:
        """Tenders a buyer published recently (title, category, closing date).

        Args:
            buyer: the buyer's name, or part of it
        """
        calls.append({"tool": "buyer_history", "buyer": buyer})
        if len(calls) > MAX_TOOL_CALLS:
            return LIMIT_MSG
        items = _scan("buyer", buyer, limit=15)
        if not items:
            return "No saved tenders from that buyer."
        return "\n".join(f"- {i.get('day','')}: {i.get('title','')} ({i.get('procurement_category','')}, closes {i.get('closing_date','')})"
                         for i in items)

    model_args = dict(model_id=MODEL_ID, region_name=vectors.REGION, boto_client_config=vectors.RETRY,
                      temperature=0.1, max_tokens=1000)
    if os.environ.get("GUARDRAIL_ID"):  # Bedrock Guardrails: prompt attacks blocked, emails and phone numbers masked
        model_args.update(guardrail_id=os.environ["GUARDRAIL_ID"], guardrail_version=os.environ.get("GUARDRAIL_VERSION", "DRAFT"),
                          guardrail_trace="enabled")
    agent = Agent(model=BedrockModel(**model_args),
                  system_prompt=SYSTEM, tools=[search_tender_documents, find_by_reference, get_tender, buyer_history], callback_handler=None)
    prompt = question if not ocid else f"{question}\n(The question is about tender {ocid}.)"
    t0 = time.time()
    result = agent(prompt)
    # Nova writes its reasoning in <thinking> tags; the user gets the answer only.
    answer = re.sub(r"<thinking>.*?</thinking>", "", str(result), flags=re.S).strip()
    cited = CITE.findall(answer)
    valid = [c for c in cited if c in seen]
    if not answer:  # the model produced no answer text: treat as "not found" rather than show nothing
        answer = NOT_FOUND
    refused = bool(REFUSAL.search(answer))
    usage = {}
    try:
        usage = dict(result.metrics.accumulated_usage)
    except Exception:
        pass
    return {"answer": answer, "refused": refused, "guardrail_intervened": getattr(result, "stop_reason", "") == "guardrail_intervened",
            "sources": [{k: seen[c].get(k) for k in ("chunk_id", "ocid", "doc", "page", "url")} for c in dict.fromkeys(valid)],
            "invalid_citations": [c for c in cited if c not in seen],
            "grounded": refused or (bool(cited) and len(valid) == len(cited)),
            "retrieved": list(seen.values()), "tool_calls": calls, "seconds": round(time.time() - t0, 1), "usage": usage}
