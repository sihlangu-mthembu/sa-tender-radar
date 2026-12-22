"""Export saved tenders from DynamoDB to S3 for the SageMaker pipeline.

Label: the category the BUYER chose on eTenders (goods, services or works), untouched. Until 22 December 2026 the label
was procurement_category, where our own keyword rule had set "Consultancy": the model was partly marked on that rule.
Letters about finished tenders are left out. Text: title, description and buyer.
Split by time, not at random: train on older tenders, test on the newest 20% of days, so the score reflects
tenders the model has never seen. Rare categories (< MIN_PER_CLASS examples) are left out rather than guessed.

Usage: python ml/export.py s3://bucket/runs/<run_id>/data
"""
import csv
import io
import json
import os
import sys
from collections import Counter

import boto3

MIN_PER_CLASS = int(os.environ.get("MIN_PER_CLASS", "15"))
TABLE = os.environ.get("TENDERS_TABLE", "ai-tender-radar")
REGION = os.environ.get("TENDERS_REGION", "eu-north-1")
FIELDS = ["ocid", "day", "title", "description", "buyer", "buyer_type"]


def scan():
    t = boto3.resource("dynamodb", region_name=REGION).Table(TABLE)
    kw, items = {}, []
    while True:
        page = t.scan(**kw)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return items
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def build(items):
    rows = []
    for i in items:
        cat = str(i.get("buyer_category") or "").strip().lower()
        if i.get("day") == "run" or (i.get("notice_type") or "Tender") != "Tender":
            continue
        text = f"{i.get('title', '')}. {i.get('description', '')}".strip()
        if len(text) < 15:
            continue
        rows.append({k: str(i.get(k, "")).replace("\n", " ")[:3000] for k in FIELDS} | {"label": cat})
    labelled = [r for r in rows if r["label"] and r["label"].lower() not in ("unspecified", "other", "none")]
    counts = Counter(r["label"] for r in labelled)
    keep = {c for c, n in counts.items() if n >= MIN_PER_CLASS}
    labelled = [r for r in labelled if r["label"] in keep]
    days = sorted({r["day"] for r in labelled})
    cut = days[int(len(days) * 0.8)] if len(days) >= 5 else None
    train = [r for r in labelled if cut is None or r["day"] < cut]
    test = [r for r in labelled if cut is not None and r["day"] >= cut]
    train.sort(key=lambda r: (r["day"], r["ocid"]))
    seen = {(r["title"].lower(), r["buyer"].lower()) for r in train}          # a re-advert is not a fair test question
    repeats = len(test)
    test = [r for r in test if (r["title"].lower(), r["buyer"].lower()) not in seen]
    repeats -= len(test)
    score = test                                                               # only tenders the model has not seen
    stats = {"tenders": len(items), "usable_text": len(rows), "labelled": len(labelled), "classes": len(keep),
             "class_counts": dict(counts.most_common()), "dropped_rare_classes": sorted(set(counts) - keep),
             "train": len(train), "repeats_removed_from_test": repeats, "test": len(test), "split_day": cut, "first_day": days[0] if days else None,
             "last_day": days[-1] if days else None, "score": len(score)}
    return train, test, score, stats


def to_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS + ["label"])
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()


if __name__ == "__main__":
    dest = sys.argv[1].rstrip("/")
    bucket, prefix = dest[5:].split("/", 1)
    train, test, score, stats = build(scan())
    s3 = boto3.client("s3")
    for name, rows in (("train", train), ("test", test), ("score", score)):
        s3.put_object(Bucket=bucket, Key=f"{prefix}/{name}/{name}.csv", Body=to_csv(rows))
        local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", name)
        os.makedirs(local, exist_ok=True)
        with open(f"{local}/{name}.csv", "wb") as f:
            f.write(to_csv(rows))
    os.makedirs("results", exist_ok=True)
    json.dump(stats, open("results/sagemaker_data.json", "w"), indent=1)
    print(json.dumps({k: v for k, v in stats.items() if k != "class_counts"}, indent=1))
    if stats["test"] < 30 or stats["classes"] < 2:
        sys.exit(f"Not enough labelled tenders to train and test honestly: {stats['test']} test rows, {stats['classes']} classes")
