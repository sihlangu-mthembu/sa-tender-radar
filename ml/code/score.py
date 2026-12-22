"""SageMaker processing step (runs only if the model passed the gate), on tenders the model was never trained on:

1. flags tenders whose text strongly suggests another category than the one the buyer chose. A supplier who filters
   eTenders by category would never see these, so they are candidates for a second look, not corrections;
2. measures drift: is what is being published now still like what the model learned from?
"""
import json
import os
import re
import sys
import tarfile

import joblib
import numpy as np
import pandas as pd

BASE = os.environ.get("ML_BASE", "/opt/ml/processing")
THRESHOLD = float(os.environ.get("FLAG_CONFIDENCE", "0.8"))
sys.path.insert(0, f"{BASE}/lib")
from train import text  # noqa: E402


def psi(old, new, labels):
    """Population stability index. Rule of thumb: under 0.1 steady, over 0.25 the mix has really changed."""
    a, b = (np.array([max((s == c).mean(), 0.005) for c in labels]) for s in (old, new))
    a, b = a / a.sum(), b / b.sum()
    return float(((b - a) * np.log(b / a)).sum())


def drift(train, now, pred, labels):
    tokens = lambda df: text(df).map(lambda t: set(re.findall(r"[a-z]{3,}", t)))  # noqa: E731
    vocab = set().union(*tokens(train))
    unseen = float(np.mean([len(t - vocab) / max(len(t), 1) for t in tokens(now)]))
    out = {"category_mix_psi": round(psi(train["label"], now["label"], labels), 3),
           "prediction_mix_psi": round(psi(train["label"], pd.Series(pred), labels), 3),
           "unseen_words_pct": round(100 * unseen, 1), "new_buyers_pct": round(100 * float((~now["buyer"].isin(set(train["buyer"]))).mean()), 1)}
    worst = max(out["category_mix_psi"], out["prediction_mix_psi"])
    out["verdict"] = "retrain and check the feed" if worst > 0.25 or unseen > 0.3 else "watch" if worst > 0.1 or unseen > 0.2 else "steady"
    return out


if __name__ == "__main__":
    with tarfile.open(f"{BASE}/model/model.tar.gz") as t:
        t.extractall(f"{BASE}/model")
    model = joblib.load(f"{BASE}/model/model.joblib")
    df = pd.read_csv(f"{BASE}/score/score.csv", dtype=str, keep_default_na=False)
    train = pd.read_csv(f"{BASE}/train/train.csv", dtype=str, keep_default_na=False)
    proba = model.predict_proba(text(df))
    best = model.classes_[proba.argmax(axis=1)]
    flags = [{"ocid": r["ocid"], "day": r["day"], "title": r["title"][:160], "buyer": r["buyer"][:120], "buyer_chose": r["label"],
              "text_suggests": b, "confidence": round(float(p.max()), 3)}
             for (_, r), p, b in zip(df.iterrows(), proba, best) if b != r["label"] and p.max() >= THRESHOLD]
    flags.sort(key=lambda f: -f["confidence"])
    out = {"scored": len(df), "flagged": len(flags), "threshold": THRESHOLD, "drift": drift(train, df, best, list(model.classes_)),
           "tenders": flags[:50]}
    os.makedirs(f"{BASE}/flags", exist_ok=True)
    json.dump(out, open(f"{BASE}/flags/flags.json", "w"), indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "tenders"}))
