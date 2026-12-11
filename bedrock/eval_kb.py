"""Managed Amazon Bedrock Knowledge Base vs the hand-built retrieval, on the same questions.

The listings test (eval_listings.py) indexes the past week's tender listings by hand: our own Titan embedding calls,
our own S3 Vectors index, one passage per tender. This script gives the SAME listings to a Bedrock Knowledge Base
(Titan embeddings, S3 Vectors storage, no chunking: one document per tender), runs the SAME 30 answerable and
10 made-up questions from results/bedrock_listings_eval.json, and scores with the same code-checked rules:

- retrieval: is the right tender among the top 6 results?
- answers: RetrieveAndGenerate with the same model (Nova Lite); right date / right buyer, refusals on made-up tenders.

Usage: python bedrock/eval_kb.py <ml_bucket> <kb_role_arn>     Writes results/bedrock_kb_eval.json.
"""
import json
import os
import re
import sys
import time

import boto3
from botocore.config import Config

sys.path.insert(0, "bedrock")
from tenderqa_bedrock import vectors  # noqa: E402

BUCKET, ROLE = sys.argv[1], sys.argv[2]
REGION = vectors.REGION
NAME, INDEX, PREFIX = "tender-radar-listings", "tender-kb", "kb/listings/"
MODEL_ARN = f"arn:aws:bedrock:{REGION}::foundation-model/{vectors.EMBED_MODEL}"
cfg = Config(retries={"max_attempts": 10, "mode": "adaptive"})
agent = boto3.client("bedrock-agent", region_name=REGION, config=cfg)
rt = boto3.client("bedrock-agent-runtime", region_name=REGION, config=cfg)
s3 = boto3.client("s3", region_name=REGION)
s3v = boto3.client("s3vectors", region_name=REGION)
acct = boto3.client("sts").get_caller_identity()["Account"]
mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731

prev = json.load(open("results/bedrock_listings_eval.json"))
rows, passages_ocids = prev["rows"], None

# ---- 1. the same listings, one document per tender, with the ocid as metadata ----
table = boto3.resource("dynamodb", region_name=os.environ.get("TENDERS_REGION", "eu-north-1")).Table("tender-radar-tenders")
items, kw = [], {}
while True:
    page = table.scan(**kw)
    items += page.get("Items", [])
    if "LastEvaluatedKey" not in page:
        break
    kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
since = prev["summary"]["since"]
s = lambda i, k: str(i.get(k) or "").strip()  # noqa: E731
recent = list({s(i, "ocid"): i for i in items if s(i, "ocid") and s(i, "title") and s(i, "day") >= since}.values())
have = set()
for pg in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=PREFIX):
    have |= {o["Key"] for o in pg.get("Contents", [])}
want = {f"{PREFIX}{s(i, 'ocid')}.txt" for i in recent}
for key in have - want - {k + ".metadata.json" for k in want}:  # listings older than the window
    s3.delete_object(Bucket=BUCKET, Key=key)
for i in recent:  # only new listings are written, so a re-run re-embeds nothing that is already indexed
    key = f"{PREFIX}{s(i, 'ocid')}.txt"
    if key in have:
        continue
    text = (f"Tender: {s(i, 'title')} | Ref: {s(i, 'reference')} | Buyer: {s(i, 'buyer')} | Closing date: {s(i, 'closing_date')} | "
            f"Category: {s(i, 'procurement_category')} | Province: {s(i, 'province')}\n{s(i, 'description')[:2500]}")
    s3.put_object(Bucket=BUCKET, Key=key, Body=text.encode())
    s3.put_object(Bucket=BUCKET, Key=key + ".metadata.json",
                  Body=json.dumps({"metadataAttributes": {"ocid": s(i, "ocid")}}).encode())
print(f"{len(recent)} listings written to s3://{BUCKET}/{PREFIX}", flush=True)

# ---- 2. vector index + knowledge base + data source (created once, reused) ----
vb = vectors.bucket()
try:
    s3v.get_index(vectorBucketName=vb, indexName=INDEX)
except s3v.exceptions.NotFoundException:
    s3v.create_index(vectorBucketName=vb, indexName=INDEX, dataType="float32", dimension=1024, distanceMetric="cosine",
                     metadataConfiguration={"nonFilterableMetadataKeys": ["AMAZON_BEDROCK_TEXT", "AMAZON_BEDROCK_METADATA"]})
index_arn = f"arn:aws:s3vectors:{REGION}:{acct}:bucket/{vb}/index/{INDEX}"
kb = next((k for k in agent.list_knowledge_bases(maxResults=100)["knowledgeBaseSummaries"] if k["name"] == NAME), None)
if kb:
    kb_id = kb["knowledgeBaseId"]
else:
    for attempt in range(6):  # a new IAM role can take a few seconds to be usable by Bedrock
        try:
            kb_id = agent.create_knowledge_base(
                name=NAME, roleArn=ROLE, description="Tender listings, one document per tender (compared with the hand-built index)",
                knowledgeBaseConfiguration={"type": "VECTOR", "vectorKnowledgeBaseConfiguration": {
                    "embeddingModelArn": MODEL_ARN,
                    "embeddingModelConfiguration": {"bedrockEmbeddingModelConfiguration": {"dimensions": 1024}}}},
                storageConfiguration={"type": "S3_VECTORS", "s3VectorsConfiguration": {"indexArn": index_arn}})["knowledgeBase"]["knowledgeBaseId"]
            break
        except agent.exceptions.ValidationException as e:
            print("create_knowledge_base:", str(e)[:200], flush=True)
            time.sleep(15)
    else:
        sys.exit("could not create the knowledge base")
for _ in range(30):
    if agent.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]["status"] == "ACTIVE":
        break
    time.sleep(5)
ds = next((d for d in agent.list_data_sources(knowledgeBaseId=kb_id)["dataSourceSummaries"] if d["name"] == "listings"), None)
ds_id = ds["dataSourceId"] if ds else agent.create_data_source(
    knowledgeBaseId=kb_id, name="listings", dataDeletionPolicy="DELETE",
    dataSourceConfiguration={"type": "S3", "s3Configuration": {"bucketArn": f"arn:aws:s3:::{BUCKET}", "inclusionPrefixes": [PREFIX]}},
    vectorIngestionConfiguration={"chunkingConfiguration": {"chunkingStrategy": "NONE"}})["dataSource"]["dataSourceId"]
t0 = time.time()
job = agent.start_ingestion_job(knowledgeBaseId=kb_id, dataSourceId=ds_id)["ingestionJob"]["ingestionJobId"]
while True:
    j = agent.get_ingestion_job(knowledgeBaseId=kb_id, dataSourceId=ds_id, ingestionJobId=job)["ingestionJob"]
    if j["status"] in ("COMPLETE", "FAILED", "STOPPED"):
        break
    time.sleep(10)
ingest = {"status": j["status"], "seconds": round(time.time() - t0), "statistics": j.get("statistics", {}),
          "failures": j.get("failureReasons", [])[:3]}
print("ingestion", json.dumps(ingest, default=str), flush=True)

# ---- 3. same questions, same checks ----
from eval_listings_checks import buyer_in, date_in  # noqa: E402

GEN_MODEL = f"arn:aws:bedrock:{REGION}:{acct}:inference-profile/{os.environ.get('MODEL_ID', 'eu.amazon.nova-lite-v1:0')}"
NOT_FOUND = re.compile(r"\b(couldn'?t|could not|cannot|can'?t|unable to) (find|locate)|\bno (information|tender)|not (found|available|mentioned)|does not (contain|include|mention)", re.I)
out = []
for r in rows:
    q = r["question"]
    hits = rt.retrieve(knowledgeBaseId=kb_id, retrievalQuery={"text": q},
                       retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": 6}})["retrievalResults"]
    ocids = [h.get("metadata", {}).get("ocid") or h["location"]["s3Location"]["uri"].rsplit("/", 1)[-1].replace(".txt", "")
             for h in hits]
    t1 = time.time()
    try:
        g = rt.retrieve_and_generate(input={"text": q}, retrieveAndGenerateConfiguration={
            "type": "KNOWLEDGE_BASE", "knowledgeBaseConfiguration": {
                "knowledgeBaseId": kb_id, "modelArn": GEN_MODEL,
                "retrievalConfiguration": {"vectorSearchConfiguration": {"numberOfResults": 6}}}})
        answer = g["output"]["text"]
        cited = sum(len(c.get("retrievedReferences", [])) for c in g.get("citations", []))
    except Exception as e:
        answer, cited = f"ERROR {type(e).__name__}: {str(e)[:150]}", 0
    refused = bool(NOT_FOUND.search(answer))
    row = {"id": r["id"], "type": r["type"], "kind": r["kind"], "question": q, "answer": answer, "refused": refused,
           "cited": cited, "seconds": round(time.time() - t1, 1)}
    if r["type"] == "answerable":
        row["tender_hit"] = r["ocid"] in ocids
        row["correct"] = (not refused) and (date_in(answer, r["gold"]) if r["kind"] == "closing_date" else buyer_in(answer, r["gold"]))
    else:
        row["correct"] = refused
    out.append(row)
    print(r["id"], "OK " if row["correct"] else "BAD", answer[:90].replace("\n", " "), flush=True)

ans = [x for x in out if x["type"] == "answerable"]
una = [x for x in out if x["type"] == "unanswerable"]
hand = prev["summary"]
summary = {
    "knowledge_base": {
        "tender_hit_at_6": mean([x["tender_hit"] for x in ans]),
        "answer_correct": mean([x["correct"] for x in ans]),
        "answer_correct_closing_date": mean([x["correct"] for x in ans if x["kind"] == "closing_date"]),
        "answer_correct_buyer": mean([x["correct"] for x in ans if x["kind"] == "buyer"]),
        "unanswerable_refused": mean([x["refused"] for x in una]),
        "answered_with_citation": mean([x["cited"] > 0 and not x["refused"] for x in ans]),
        "median_seconds": sorted(x["seconds"] for x in out)[len(out) // 2]},
    "hand_built_agent_same_questions": {k: hand.get(k) for k in (
        "tender_hit_at_k", "answer_correct", "answer_correct_closing_date", "answer_correct_buyer", "unanswerable_refused",
        "answered_with_citation", "median_seconds_per_answer")},
    "ingestion": ingest, "listings": len(recent), "knowledge_base_id": kb_id, "storage": "S3 Vectors", "chunking": "NONE",
    "generation_model": GEN_MODEL.rsplit("/", 1)[-1], "questions_from": "results/bedrock_listings_eval.json",
}
os.makedirs("results", exist_ok=True)
json.dump({"summary": summary, "rows": out}, open("results/bedrock_kb_eval.json", "w"), indent=1, default=str)
print(json.dumps(summary, indent=1, default=str))
