"""SageMaker training: tries several text models on the older tenders and keeps the best.

The choice is made only inside the training period, always training on earlier tenders and testing on later ones, the way
the model will be used. The newest tenders are never touched here: evaluate.py uses them once.
Also defines model_fn/input_fn/predict_fn so the registered model can be deployed or used for batch transform.
"""
import argparse
import json
import os

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import make_pipeline, make_union


def text(df):
    """What a reader sees: the title, the description and who is buying."""
    col = lambda c: df[c].fillna("") if c in df else ""  # noqa: E731
    return (col("title") + ". " + col("description") + " . buyer " + col("buyer")).str.lower()


def words(**kw):
    return TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True, max_features=60000, strip_accents="unicode", **kw)


def chars():
    return TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, sublinear_tf=True, max_features=80000, strip_accents="unicode")


def candidates():
    lr = lambda c: LogisticRegression(C=c, max_iter=3000, class_weight="balanced")  # noqa: E731
    return {"words, logistic regression C=1": make_pipeline(words(), lr(1.0)),
            "words, logistic regression C=4": make_pipeline(words(), lr(4.0)),
            "words and letters, logistic regression C=4": make_pipeline(make_union(words(), chars()), lr(4.0)),
            "words, naive Bayes": make_pipeline(words(), ComplementNB(alpha=0.3))}


def choose(train, folds=4):
    """Macro F1 of each candidate over forward-in-time folds. Rows must be oldest first."""
    X, y = text(train).to_numpy(), train["label"].to_numpy()
    table = []
    for name, model in candidates().items():
        scores = []
        for a, b in TimeSeriesSplit(n_splits=folds).split(X):
            if len(set(y[a])) < 2:
                continue
            scores.append(f1_score(y[b], model.fit(X[a], y[a]).predict(X[b]), average="macro", zero_division=0))
        table.append({"model": name, "macro_f1": round(float(np.mean(scores)), 4), "worst_fold": round(float(np.min(scores)), 4)})
    return sorted(table, key=lambda r: -r["macro_f1"])


def fit(train):
    train = train.sort_values("day", kind="stable")
    table = choose(train)
    model = candidates()[table[0]["model"]].fit(text(train), train["label"])
    model.comparison_ = table
    return model


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--train", default=os.environ.get("SM_CHANNEL_TRAIN", "/opt/ml/input/data/train"))
    p.add_argument("--model-dir", default=os.environ.get("SM_MODEL_DIR", "/opt/ml/model"))
    a, _ = p.parse_known_args()
    df = pd.read_csv(os.path.join(a.train, "train.csv"), dtype=str, keep_default_na=False)
    m = fit(df)
    joblib.dump(m, os.path.join(a.model_dir, "model.joblib"))
    print(json.dumps({"rows": len(df), "classes": len(m.classes_), "comparison": m.comparison_}))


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
