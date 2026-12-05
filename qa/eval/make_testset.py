"""Build the Tender Q&A test set from the indexed documents.

- answerable: Gemini reads one random chunk per tender and writes a question a supplier would ask, which
  that chunk answers, naming the tender so it can be found among all the others. The chunk is the gold context.
- unanswerable: questions about tenders that do not exist; the right answer is to say so.
Questions are generated once and saved, so later runs are scored on the same set.
"""
import json
import random
import sys

sys.path.insert(0, "qa")
from tenderqa.models import chat  # noqa: E402
from tenderqa.store import _conn  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 40
OUT = "qa/eval/testset.jsonl"

GEN = """You are writing a test for a tender question-answering system used by South African suppliers.
Below is one excerpt from the documents of the tender "{title}" (reference {ref}, buyer {buyer}).
Write ONE factual question a supplier would ask that this excerpt answers on its own: for example a deadline,
briefing session, CIDB grade, contract period, delivery location, required document, evaluation points or scope.
The question must name the tender by its reference or a short form of its title, so it can be answered when
searching across hundreds of tenders. Give the reference answer in one sentence, using only the excerpt.
If the excerpt has nothing a supplier would ask about (e.g. only a table of contents or blank form lines),
set skip to true.
Reply with JSON only: {{"question": "...", "answer": "...", "skip": false}}

Excerpt:
{text}"""

UNANSWERABLE = [
    "What CIDB grade is required for the Department of Lunar Affairs tender to build a moon base canteen?",
    "When is the compulsory briefing for the SANParks tender to supply 400 penguin wetsuits?",
    "What is the closing date for the Gauteng tender to paint the Hillbrow Tower gold?",
    "Which documents must be submitted for the Eskom tender to buy a nuclear-powered ice-cream van?",
    "How many evaluation points go to price in the Johannesburg Zoo tender for unicorn feed?",
    "What is the contract period for the Western Cape tender for a cable car to Robben Island?",
    "Who is the contact person for the Transnet tender to supply wooden locomotives?",
    "What is the budget for the KwaZulu-Natal tender to import snow for Durban beaches?",
]


def main():
    random.seed(7)
    with _conn() as c:
        rows = c.execute("""SELECT e.document, e.cmetadata FROM langchain_pg_embedding e
                            JOIN langchain_pg_collection c ON c.uuid = e.collection_id
                            WHERE c.name = 'tender_docs' AND length(e.document) > 700""").fetchall()
    by_tender = {}
    for doc, meta in rows:
        by_tender.setdefault(meta["ocid"], []).append((doc, meta))
    tenders = list(by_tender)
    random.shuffle(tenders)
    llm = chat()
    items = []
    for ocid in tenders:
        if len(items) >= N:
            break
        doc, meta = random.choice(by_tender[ocid])
        msg = llm.invoke(GEN.format(title=meta["title"], ref=meta.get("reference", ""), buyer=meta.get("buyer", ""),
                                    text=doc.split("\n", 1)[-1]))
        text = msg.content if isinstance(msg.content, str) else "".join(
            p.get("text", "") if isinstance(p, dict) else str(p) for p in msg.content)
        try:
            q = json.loads(text[text.find("{"): text.rfind("}") + 1])
        except Exception:
            continue
        if q.get("skip") or not q.get("question"):
            continue
        items.append({"id": f"a{len(items) + 1:02d}", "type": "answerable", "question": q["question"],
                      "reference": q["answer"], "gold_ocid": ocid, "gold_chunk": meta["chunk_id"]})
        print(items[-1]["id"], q["question"][:110])
    for i, q in enumerate(UNANSWERABLE):
        items.append({"id": f"u{i + 1:02d}", "type": "unanswerable", "question": q,
                      "reference": "The documents do not cover this tender."})
    with open(OUT, "w") as f:
        for it in items:
            f.write(json.dumps(it) + "\n")
    print(f"wrote {len(items)} questions to {OUT}")


if __name__ == "__main__":
    main()
