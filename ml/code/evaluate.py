"""SageMaker processing step: score the trained model on held-out (newest) tenders, against a majority-class baseline.

Writes evaluation.json; the pipeline's condition step reads metrics.macro_f1 and metrics.lift_over_baseline from it.
"""
import json
import os
import tarfile
from collections import Counter

import joblib
import pandas as pd
from sklearn.metrics import accuracy_score, classification_report, f1_score

BASE = "/opt/ml/processing"

with tarfile.open(f"{BASE}/model/model.tar.gz") as t:
    t.extractall(f"{BASE}/model")
model = joblib.load(f"{BASE}/model/model.joblib")
train = pd.read_csv(f"{BASE}/train/train.csv", dtype=str, keep_default_na=False)
test = pd.read_csv(f"{BASE}/test/test.csv", dtype=str, keep_default_na=False)
X = (test["title"] + ". " + test["description"]).str.lower()
pred = model.predict(X)
majority = Counter(train["label"]).most_common(1)[0][0]
acc = accuracy_score(test["label"], pred)
base = accuracy_score(test["label"], [majority] * len(test))
f1 = f1_score(test["label"], pred, average="macro", zero_division=0)
confusions = Counter((t, p) for t, p in zip(test["label"], pred) if t != p).most_common(8)
out = {"metrics": {"accuracy": round(acc, 4), "macro_f1": round(f1, 4), "majority_baseline_accuracy": round(base, 4),
                   "lift_over_baseline": round(acc - base, 4)},
       "test_rows": len(test), "train_rows": len(train), "majority_class": majority,
       "per_class": classification_report(test["label"], pred, output_dict=True, zero_division=0),
       "top_confusions": [{"buyer_chose": t, "model_said": p, "count": n} for (t, p), n in confusions]}
os.makedirs(f"{BASE}/evaluation", exist_ok=True)
json.dump(out, open(f"{BASE}/evaluation/evaluation.json", "w"), indent=1)
print(json.dumps(out["metrics"]))
