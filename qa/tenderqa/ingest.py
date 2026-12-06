"""Read tender documents (PDFs, and PDFs inside zips) and index them in pgvector.

A tender is a dict with the Tender Radar fields: ocid, title, buyer, reference, closing_date, documents=[{title,url}].
Scanned PDFs (no text layer), Word files and spreadsheets are skipped and counted.
"""
import io
import urllib.request
import zipfile

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from . import store
from .models import DailyQuotaUsed

# Sized for Google's free embedding tier (1,000 texts a day): ~2,800-character passages, at most 12 per tender,
# so about 80-100 tenders can be read per day. The first pages hold what bidders ask about most
# (dates, briefing, CIDB grade, returnables, evaluation points).
MAX_DOCS, MAX_PAGES, MAX_BYTES, MAX_CHUNKS = 2, 15, 15_000_000, 12
SPLITTER = RecursiveCharacterTextSplitter(chunk_size=2800, chunk_overlap=300)


def _download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "tender-radar-qa/1.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read(MAX_BYTES + 1)


def _pdfs(blob, name):
    """Yield (name, pdf_bytes) from a PDF or from the PDFs inside a zip."""
    if blob[:4] == b"%PDF":
        yield name, blob
    elif blob[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(blob))
        except zipfile.BadZipFile:
            return
        for info in z.infolist()[:20]:
            if info.filename.lower().endswith(".pdf") and info.file_size < MAX_BYTES:
                yield info.filename.rsplit("/", 1)[-1], z.read(info)


def _pages(pdf):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf))
    for i, page in enumerate(reader.pages[:MAX_PAGES]):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        yield i + 1, " ".join(text.split())


def tender_chunks(t):
    """Download a tender's documents and return (chunks, documents_read, pages_read)."""
    header = f"Tender: {t.get('title','')} | Ref: {t.get('reference') or t.get('tender_id','')} | Buyer: {t.get('buyer','')}"
    chunks, docs_read, pages_read = [], 0, 0
    # Try at most 4 files per tender and spend at most ~2 minutes on one tender, so a slow or broken
    # document server cannot use up a whole run.
    import time
    t0 = time.time()
    for d in [x for x in (t.get("documents") or []) if x.get("url")][:4]:
        if docs_read >= MAX_DOCS or time.time() - t0 > 120:
            break
        try:
            blob = _download(d["url"])
        except Exception:
            continue
        for fname, pdf in _pdfs(blob, d.get("title") or "document"):
            if docs_read >= MAX_DOCS:
                break
            try:
                pages = [(n, txt) for n, txt in _pages(pdf) if len(txt) > 40]
            except Exception:
                continue
            if sum(len(x) for _, x in pages) < 300:  # scanned image PDF: nothing to read
                continue
            docs_read += 1
            pages_read += len(pages)
            for n, txt in pages:
                for piece in SPLITTER.split_text(txt):
                    chunks.append(Document(page_content=f"{header}\n{piece}", metadata={
                        "ocid": t["ocid"], "title": t.get("title", ""), "buyer": t.get("buyer", ""),
                        "reference": t.get("reference") or t.get("tender_id", ""), "closing_date": str(t.get("closing_date", "")),
                        "province": t.get("province", ""), "doc": fname, "url": d["url"], "page": n}))
    return chunks[:MAX_CHUNKS], docs_read, pages_read


def ingest(tenders, max_tenders=60, log=print, deadline=None, open_only=True):
    """Index tenders not read before: still-open tenders only, newest first. Stops early at `deadline` (epoch seconds)."""
    import time
    from datetime import date
    today = date.today().isoformat()
    store.ensure_tables()
    vs = store.vector_store()
    tenders = [t for t in tenders if t.get("ocid") and t.get("documents") and (not open_only or str(t.get("closing_date") or "9999") >= today)]
    tenders.sort(key=lambda t: str(t.get("published") or ""), reverse=True)
    done = store.already_read(t["ocid"] for t in tenders)
    todo = [t for t in tenders if t["ocid"] not in done][:max_tenders]
    totals_left = len(todo)
    totals = {"tenders": 0, "with_text": 0, "chunks": 0, "pages": 0}
    for t in todo:
        if deadline and time.time() > deadline:
            log(f"time limit reached; {totals_left} tenders left for the next run")
            break
        totals_left -= 1
        log(f"{t['ocid']}: reading {len(t.get('documents') or [])} files")
        try:
            chunks, nd, npg = tender_chunks(t)
        except Exception as e:  # a broken file must not stop the run; record it so it is not retried forever
            log(f"{t['ocid']}: could not read ({type(e).__name__})")
            store.mark_read(t, 0, 0, 0, "error")
            continue
        if chunks:
            ids = [f"{t['ocid']}:{i}" for i in range(len(chunks))]
            for i, c in enumerate(chunks):
                c.metadata["chunk_id"] = ids[i]
            try:
                vs.add_documents(chunks, ids=ids)
            except DailyQuotaUsed as e:  # not marked as read, so the next run picks it up
                log(str(e))
                totals["stopped"] = "daily_quota"
                break
            except Exception as e:  # e.g. throttled past all retries: skip for now, retry next run
                log(f"{t['ocid']}: skipped this run ({type(e).__name__})")
                continue
            totals["with_text"] += 1
        store.mark_read(t, nd, npg, len(chunks), "ok" if chunks else "no_text")
        totals["tenders"] += 1
        totals["chunks"] += len(chunks)
        totals["pages"] += npg
        log(f"{t['ocid']}: docs={nd} pages={npg} chunks={len(chunks)} {t.get('title','')[:60]}")
    return totals
