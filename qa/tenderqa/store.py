"""pgvector store (LangChain PGVector) plus a small table that records which tenders were read."""
import json
import os
from functools import lru_cache
from urllib.parse import quote

COLLECTION = "tender_docs"


@lru_cache
def db_url() -> str:
    """postgresql+psycopg URL from DATABASE_URL, or on AWS from the RDS-managed secret."""
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    import boto3
    s = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["DB_SECRET_ARN"])["SecretString"])
    host, name = os.environ["DB_HOST"], os.environ.get("DB_NAME", "tenderqa")
    return f"postgresql+psycopg://{quote(s['username'])}:{quote(s['password'], safe='')}@{host}:5432/{name}?sslmode=require"


@lru_cache
def vector_store():
    from langchain_postgres import PGVector
    from .models import DIM, GeminiEmbeddings
    return PGVector(GeminiEmbeddings(), connection=db_url(), collection_name=COLLECTION, embedding_length=DIM,
                    use_jsonb=True, create_extension=True)


def _conn():
    import psycopg
    return psycopg.connect(db_url().replace("postgresql+psycopg://", "postgresql://"), autocommit=True)


def ensure_tables():
    with _conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS tender_ingest (
            ocid text PRIMARY KEY, title text, buyer text, closing_date text, documents_read int,
            pages_read int, chunks int, status text, at timestamptz DEFAULT now())""")


def already_read(ocids):
    with _conn() as c:
        rows = c.execute("SELECT ocid FROM tender_ingest WHERE ocid = ANY(%s)", (list(ocids),)).fetchall()
    return {r[0] for r in rows}


def mark_read(t, documents_read, pages_read, chunks, status):
    with _conn() as c:
        c.execute("""INSERT INTO tender_ingest (ocid, title, buyer, closing_date, documents_read, pages_read, chunks, status)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                     ON CONFLICT (ocid) DO UPDATE SET documents_read=EXCLUDED.documents_read, pages_read=EXCLUDED.pages_read,
                     chunks=EXCLUDED.chunks, status=EXCLUDED.status, at=now()""",
                  (t["ocid"], t.get("title", ""), t.get("buyer", ""), str(t.get("closing_date", "")),
                   documents_read, pages_read, chunks, status))


def stats():
    with _conn() as c:
        r = c.execute("SELECT count(*), coalesce(sum(chunks),0), coalesce(sum(pages_read),0), "
                      "count(*) FILTER (WHERE chunks > 0) FROM tender_ingest").fetchone()
    return {"tenders_seen": r[0], "tenders_with_text": r[3], "pages": int(r[2]), "chunks": int(r[1])}
