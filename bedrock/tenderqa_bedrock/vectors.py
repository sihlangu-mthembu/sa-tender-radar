"""Tender passages in Amazon S3 Vectors, embedded with Amazon Titan Text Embeddings V2 on Bedrock.

Same passages and ids as the pgvector version (qa/tenderqa/ingest.py: "<ocid>:<n>"), so the two can be scored
on the same test set. The passage text is stored as non-filterable metadata; ocid is filterable, so a question
about one tender searches only that tender.
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import boto3
from botocore.config import Config

# New accounts get low Bedrock request quotas: back off and retry instead of failing a whole indexing run.
RETRY = Config(retries={"max_attempts": 12, "mode": "adaptive"})

REGION = os.environ.get("AWS_REGION", "eu-north-1")
EMBED_MODEL = os.environ.get("EMBED_MODEL_ID", "amazon.titan-embed-text-v2:0")
DIM = int(os.environ.get("EMBED_DIM", "1024"))
K = int(os.environ.get("QA_K", "6"))
# Cosine distance above which a passage is dropped as "not relevant". Set from the listings test (10 Dec 2026):
# right tenders reached 0.63 and the nearest passage to a made-up question was 0.40, so distance alone cannot
# separate them; the cut-off is loose and refusing is left to the model, checked by the citation rule.
MAX_DISTANCE = float(os.environ.get("QA_MAX_DISTANCE", "0.9"))


def bucket():
    return os.environ.get("VECTOR_BUCKET") or f"tender-radar-vectors-{boto3.client('sts').get_caller_identity()['Account']}"


def index_name():
    return os.environ.get("VECTOR_INDEX", "tender-docs")


@lru_cache
def _bedrock():
    return boto3.client("bedrock-runtime", region_name=REGION, config=RETRY)


@lru_cache
def _s3v():
    return boto3.client("s3vectors", region_name=REGION)


def embed(text: str) -> list:
    body = json.dumps({"inputText": text[:40000], "dimensions": DIM, "normalize": True})
    out = _bedrock().invoke_model(modelId=EMBED_MODEL, body=body, contentType="application/json", accept="application/json")
    return json.loads(out["body"].read())["embedding"]


def embed_many(texts, workers=2):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(embed, texts))


def recreate_index():
    """Fresh index for a repeatable evaluation. Creates the vector bucket the first time."""
    b, i = bucket(), index_name()
    s3v = _s3v()
    try:
        s3v.create_vector_bucket(vectorBucketName=b)
    except s3v.exceptions.ConflictException:
        pass
    try:
        s3v.delete_index(vectorBucketName=b, indexName=i)
    except s3v.exceptions.NotFoundException:
        pass
    s3v.create_index(vectorBucketName=b, indexName=i, dataType="float32", dimension=DIM, distanceMetric="cosine",
                     metadataConfiguration={"nonFilterableMetadataKeys": ["text", "url", "title"]})


def put_passages(passages):
    """passages: [{"id", "text", "ocid", "title", "buyer", "reference", "doc", "url", "page"}]"""
    vecs = embed_many([p["text"] for p in passages])
    rows = [{"key": p["id"], "data": {"float32": v},
             "metadata": {"ocid": p["ocid"], "chunk_id": p["id"], "text": p["text"], "title": p.get("title", "")[:300],
                          "buyer": p.get("buyer", "")[:200], "reference": str(p.get("reference", ""))[:100],
                          "doc": str(p.get("doc", ""))[:200], "url": p.get("url", ""), "page": int(p.get("page") or 0)}}
            for p, v in zip(passages, vecs)]
    for i in range(0, len(rows), 100):
        _s3v().put_vectors(vectorBucketName=bucket(), indexName=index_name(), vectors=rows[i:i + 100])
    return len(rows)


def search(question: str, ocid: str = "", k: int = K):
    """Top-k passages: [{"chunk_id", "ocid", "distance", "text", ...}], nearest first."""
    args = dict(vectorBucketName=bucket(), indexName=index_name(), queryVector={"float32": embed(question)},
                topK=k, returnMetadata=True, returnDistance=True)
    if ocid:
        args["filter"] = {"ocid": {"$eq": ocid}}
    out = _s3v().query_vectors(**args)
    return [{**v.get("metadata", {}), "chunk_id": v["key"], "distance": round(float(v.get("distance", 1.0)), 4)}
            for v in out.get("vectors", [])]
