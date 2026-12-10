"""Training as a SageMaker Processing job, for accounts whose training-instance quota is 0.

Same model and code as train.py (imported from /opt/ml/processing/lib); writes model.tar.gz in the layout a
training job produces, so Evaluate, Register and Score use it unchanged.
"""
import json
import os
import sys
import tarfile

import joblib
import pandas as pd

sys.path.insert(0, "/opt/ml/processing/lib")
from train import fit  # noqa: E402

BASE = "/opt/ml/processing"
df = pd.read_csv(f"{BASE}/train/train.csv", dtype=str, keep_default_na=False)
model = fit(df, float(os.environ.get("C", "4.0")))
os.makedirs(f"{BASE}/model_out", exist_ok=True)
joblib.dump(model, "/tmp/model.joblib")
with tarfile.open(f"{BASE}/model_out/model.tar.gz", "w:gz") as t:
    t.add("/tmp/model.joblib", arcname="model.joblib")
print(json.dumps({"rows": len(df), "classes": len(model.classes_), "trained_in": "processing job"}))
