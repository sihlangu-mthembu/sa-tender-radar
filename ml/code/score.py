"""SageMaker processing step (runs only if the model passed the gate): flag recent tenders whose text strongly
suggests a different category from the one the buyer chose. A supplier who filters eTenders by category would
never see these, so they are candidates for a second look, not corrections."""
import json
import os
import tarfile

import joblib
import pandas as pd

BASE = "/opt/ml/processing"
THRESHOLD = float(os.environ.get("FLAG_CONFIDENCE", "0.8"))

with tarfile.open(f"{BASE}/model/model.tar.gz") as t:
    t.extractall(f"{BASE}/model")
model = joblib.load(f"{BASE}/model/model.joblib")
df = pd.read_csv(f"{BASE}/score/score.csv", dtype=str, keep_default_na=False)
proba = model.predict_proba((df["title"] + ". " + df["description"]).str.lower())
flags = []
for (_, r), p in zip(df.iterrows(), proba):
    best = model.classes_[p.argmax()]
    if best != r["label"] and p.max() >= THRESHOLD:
        flags.append({"ocid": r["ocid"], "day": r["day"], "title": r["title"][:160], "buyer": r["buyer"][:120],
                      "buyer_chose": r["label"], "text_suggests": best, "confidence": round(float(p.max()), 3)})
flags.sort(key=lambda f: -f["confidence"])
os.makedirs(f"{BASE}/flags", exist_ok=True)
json.dump({"scored": len(df), "flagged": len(flags), "threshold": THRESHOLD, "tenders": flags[:50]},
          open(f"{BASE}/flags/flags.json", "w"), indent=1)
print(f"scored {len(df)}, flagged {len(flags)} at confidence >= {THRESHOLD}")
