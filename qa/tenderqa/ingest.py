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

MAX_DOCS, MAX_PAGES, MAX_BYTES, MAX_CHUNKS = 2, 20, 15_000_000, 40
SPLITTER = RecursiveCharacterTextSplitter(chunk_size=1400, chunk_overlap=200)


def _download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "tender-radar-qa/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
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
    for d in (t.get("documents") or []):
        if docs_read >= MAX_DOCS or not d.get("url"):
            continue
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


def ingest(tenders, max_tenders=60, log=print, deadline=None):
    """Index tenders not read before, newest closing date first. Stops early at `deadline` (epoch seconds)."""
    import time
    store.ensure_tables()
    vs = store.vector_store()
    tenders = [t for t in tenders if t.get("ocid") and t.get("documents")]
    done = store.already_read(t["ocid"] for t in tenders)
    todo = [t for t in tenders if t["ocid"] not in done][:max_tenders]
    totals_left = len(todo)
    totals = {"tenders": 0, "with_text": 0, "chunks": 0, "pages": 0}
    for t in todo:
        if deadline and time.time() > deadline:
            log(f"time limit reached; {totals_left} tenders left for the next run")
            break
        totals_left -= 1
        chunks, nd, npg = tender_chunks(t)
        if chunks:
            ids = [f"{t['ocid']}:{i}" for i in range(len(chunks))]
            for i, c in enumerate(chunks):
                c.metadata["chunk_id"] = ids[i]
            vs.add_documents(chunks, ids=ids)
            totals["with_text"] += 1
        store.mark_read(t, nd, npg, len(chunks), "ok" if chunks else "no_text")
        totals["tenders"] += 1
        totals["chunks"] += len(chunks)
        totals["pages"] += npg
        log(f"{t['ocid']}: docs={nd} pages={npg} chunks={len(chunks)} {t.get('title','')[:60]}")
    return totals
