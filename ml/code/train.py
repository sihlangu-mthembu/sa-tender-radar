"""SageMaker training script (scikit-learn container): TF-IDF + logistic regression over title and description.

Also defines model_fn/input_fn/predict_fn so the registered model can be deployed or used for batch transform.
"""
import argparse
import json
import os

import joblib
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline


def text(df):
    return (df["title"].fillna("") + ". " + df["description"].fillna("")).str.lower()


def fit(train, c=4.0):
    model = make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True, max_features=60000, strip_accents="unicode"),
        LogisticRegression(C=c, max_iter=3000, class_weight="balanced"))
    model.fit(text(train), train["label"])
    return model


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--c", type=float, default=4.0)
    p.add_argument("--train", default=os.environ.get("SM_CHANNEL_TRAIN", "/opt/ml/input/data/train"))
    p.add_argument("--model-dir", default=os.environ.get("SM_MODEL_DIR", "/opt/ml/model"))
    a = p.parse_args()
    df = pd.read_csv(os.path.join(a.train, "train.csv"), dtype=str, keep_default_na=False)
    m = fit(df, a.c)
    joblib.dump(m, os.path.join(a.model_dir, "model.joblib"))
    print(json.dumps({"rows": len(df), "classes": len(m.classes_)}))


# ---- inference (used if the registered model is deployed) ----
def model_fn(model_dir):
    return joblib.load(os.path.join(model_dir, "model.joblib"))


def input_fn(body, content_type):
    if content_type == "application/json":
        rows = json.loads(body)
        return pd.DataFrame(rows if isinstance(rows, list) else [rows])
    raise ValueError(f"unsupported content type {content_type}")


def predict_fn(df, model):
    proba = model.predict_proba(text(df))
    return [{"label": model.classes_[i.argmax()], "confidence": round(float(i.max()), 3)} for i in proba]
