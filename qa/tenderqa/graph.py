"""Tender Q&A agent as a LangGraph state graph.

    retrieve ──(relevant chunks?)──► answer ──► check_citations ──► END
        └──────────(none)─────────► not_found ─────────────────────► END

The model answers only from numbered excerpts and must cite them; check_citations maps the
citations back to document, page and link, and flags an answer that cites nothing.
"""
import os
import re
from typing import Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from .store import vector_store

K = int(os.environ.get("QA_K", "6"))
MAX_DISTANCE = float(os.environ.get("QA_MAX_DISTANCE", "0.55"))  # cosine distance; larger = less similar
NOT_FOUND = "I couldn't find that in the tender documents I've read."

PROMPT = """You help a South African supplier decide whether and how to bid on public tenders.
Answer the question using ONLY the numbered excerpts from tender documents below.
- Cite every fact with the excerpt number in square brackets, like [2].
- Give dates, amounts, CIDB grades and document names exactly as written.
- If the excerpts are about a different tender than the one asked about, or do not contain the answer,
  reply exactly: "{not_found}"
- Be brief: at most 4 sentences or 5 bullet points.

Question: {question}

Excerpts:
{context}"""


class QAState(TypedDict, total=False):
    question: str
    ocid: Optional[str]
    hits: list        # [(Document, distance)]
    answer: str
    sources: list
    grounded: bool


def retrieve(state: QAState) -> QAState:
    flt = {"ocid": {"$eq": state["ocid"]}} if state.get("ocid") else None
    hits = vector_store().similarity_search_with_score(state["question"], k=K, filter=flt)
    return {"hits": [(d, s) for d, s in hits if s <= MAX_DISTANCE]}


def route(state: QAState) -> str:
    return "answer" if state.get("hits") else "not_found"


def answer(state: QAState) -> QAState:
    from .models import chat
    context = "\n\n".join(f"[{i + 1}] ({d.metadata.get('doc')}, p.{d.metadata.get('page')})\n{d.page_content}"
                          for i, (d, _) in enumerate(state["hits"]))
    msg = chat().invoke(PROMPT.format(question=state["question"], context=context, not_found=NOT_FOUND))
    text = msg.content if isinstance(msg.content, str) else "".join(
        p.get("text", "") if isinstance(p, dict) else str(p) for p in msg.content)
    return {"answer": text.strip()}


def check_citations(state: QAState) -> QAState:
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", state["answer"]) if 0 < int(n) <= len(state["hits"])})
    sources = [{"n": n, "title": state["hits"][n - 1][0].metadata.get("title"),
                "doc": state["hits"][n - 1][0].metadata.get("doc"), "page": state["hits"][n - 1][0].metadata.get("page"),
                "url": state["hits"][n - 1][0].metadata.get("url"), "ocid": state["hits"][n - 1][0].metadata.get("ocid")}
               for n in cited]
    refused = NOT_FOUND.lower()[:30] in state["answer"].lower()
    return {"sources": sources, "grounded": bool(sources) or refused}


def not_found(state: QAState) -> QAState:
    return {"answer": NOT_FOUND, "sources": [], "grounded": True}


def build():
    g = StateGraph(QAState)
    for name, fn in [("retrieve", retrieve), ("answer", answer), ("check_citations", check_citations),
                     ("not_found", not_found)]:
        g.add_node(name, fn)
    g.add_edge(START, "retrieve")
    g.add_conditional_edges("retrieve", route, {"answer": "answer", "not_found": "not_found"})
    g.add_edge("answer", "check_citations")
    g.add_edge("check_citations", END)
    g.add_edge("not_found", END)
    return g.compile()


_APP = None


def ask(question: str, ocid: Optional[str] = None) -> dict:
    global _APP
    _APP = _APP or build()
    s = _APP.invoke({"question": question, "ocid": ocid})
    return {"question": question, "answer": s["answer"], "sources": s.get("sources", []),
            "grounded": s.get("grounded", False),
            "contexts": [d.page_content for d, _ in s.get("hits", [])],
            "retrieved": [{"chunk_id": d.metadata.get("chunk_id"), "ocid": d.metadata.get("ocid"), "distance": round(float(x), 4)}
                          for d, x in s.get("hits", [])]}
