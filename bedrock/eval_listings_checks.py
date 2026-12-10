"""Answer checks shared by the listings test and the Knowledge Base comparison: no model grades answers."""
import re
from datetime import date


def date_in(answer, day):
    """True if the answer states `day` in any common written form."""
    d = date.fromisoformat(day)
    forms = {day, d.strftime("%d %B %Y"), f"{d.day} {d:%B %Y}", d.strftime("%B %d, %Y"), f"{d:%B} {d.day}, {d.year}",
             d.strftime("%d/%m/%Y"), f"{d.day} {d:%b} {d.year}", d.strftime("%d %b %Y")}
    a = answer.lower()
    return any(f.lower() in a for f in forms)


def norm(t):
    return re.sub(r"[^a-z0-9 ]", " ", t.lower()).split()


def buyer_in(answer, buyer):
    """True if most of the buyer's distinctive words appear in the answer."""
    stop = {"of", "the", "and", "for", "department", "municipality", "local", "district", "sa", "south", "africa"}
    words = [w for w in norm(buyer) if w not in stop and len(w) > 2] or norm(buyer)
    got = set(norm(answer))
    return sum(w in got for w in words) / len(words) >= 0.6
