"""SageMaker processing step: the one test on the newest tenders, against always guessing the commonest category.

Writes evaluation.json; the pipeline's condition step reads metrics.macro_f1 and metrics.lift_over_baseline from it.
"""
import json
import os
import sys
import tarfile
from collections import Counter

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, classification_report, f1_score

BASE = os.environ.get("ML_BASE", "/opt/ml/processing")
sys.path.insert(0, f"{BASE}/lib")
from train import text  # noqa: E402

with tarfile.open(f"{BASE}/model/model.tar.gz") as t:
    t.extractall(f"{BASE}/model")
model = joblib.load(f"{BASE}/model/model.joblib")
train = pd.read_csv(f"{BASE}/train/train.csv", dtype=str, keep_default_na=False)
test = pd.read_csv(f"{BASE}/test/test.csv", dtype=str, keep_default_na=False)
y, pred = test["label"].to_numpy(), model.predict(text(test))
majority = Counter(train["label"]).most_common(1)[0][0]
macro = lambda a, b: f1_score(a, b, average="macro", zero_division=0)  # noqa: E731
acc, base = accuracy_score(y, pred), float(np.mean(y == majority))
rng = np.random.default_rng(7)
boot = [macro(y[i], pred[i]) for i in (rng.integers(0, len(y), len(y)) for _ in range(500))]
known = test["buyer"].isin(set(train["buyer"])).to_numpy()
confusions = Counter((t, p) for t, p in zip(y, pred) if t != p).most_common(8)
out = {"metrics": {"accuracy": round(acc, 4), "macro_f1": round(macro(y, pred), 4), "majority_baseline_accuracy": round(base, 4),
                   "majority_baseline_macro_f1": round(macro(y, np.full(len(y), majority)), 4),
                   "lift_over_baseline": round(acc - base, 4)},
       "macro_f1_95": [round(float(np.quantile(boot, q)), 3) for q in (0.025, 0.975)],
       "new_buyers": {"rows": int((~known).sum()), "accuracy": round(accuracy_score(y[~known], pred[~known]), 4) if (~known).any() else None},
       "test_rows": len(test), "train_rows": len(train), "majority_class": majority, "model_comparison": model.comparison_,
       "per_class": classification_report(y, pred, output_dict=True, zero_division=0),
       "top_confusions": [{"buyer_chose": t, "model_said": p, "count": n} for (t, p), n in confusions]}
os.makedirs(f"{BASE}/evaluation", exist_ok=True)
json.dump(out, open(f"{BASE}/evaluation/evaluation.json", "w"), indent=1)
print(json.dumps({"metrics": out["metrics"], "comparison": model.comparison_}))
