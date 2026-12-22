"""The pipeline's own four steps (train, evaluate, gate, score) on this machine, for accounts where AWS allows no SageMaker
machines yet. Same code and data; nothing is registered, and the results say where they ran.

Usage: python ml/run_without_sagemaker.py <run_id>      (after export.py has written data/ next to this file)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ML = Path(__file__).resolve().parent
MIN_MACRO_F1 = float(os.environ.get("MIN_MACRO_F1", "0.5"))


def main(run_id, data=ML / "data", out=Path("results")):
    base = Path(tempfile.mkdtemp())
    for name in ("train", "test", "score"):
        shutil.copytree(data / name, base / name)
    (base / "lib").mkdir(); shutil.copy(ML / "code/train.py", base / "lib")
    step = lambda f: subprocess.run([sys.executable, ML / "code" / f], env={**os.environ, "ML_BASE": str(base)}, check=True)  # noqa: E731
    step("train_in_processing.py")
    (base / "model").mkdir(); shutil.copy(base / "model_out/model.tar.gz", base / "model")
    step("evaluate.py")
    ev = json.loads((base / "evaluation/evaluation.json").read_text())
    passed = ev["metrics"]["macro_f1"] >= MIN_MACRO_F1 and ev["metrics"]["lift_over_baseline"] > 0
    flags = None
    if passed:
        step("score.py"); flags = json.loads((base / "flags/flags.json").read_text())
    before = json.loads((out / "sagemaker.json").read_text()) if (out / "sagemaker.json").exists() else {}
    keep = ("metrics", "macro_f1_95", "model_comparison", "new_buyers", "test_rows", "train_rows", "majority_class", "top_confusions")
    res = {"run_id": run_id, "pipeline_status": "Succeeded" if passed else "Failed",
           "ran_on": "GitHub Actions, same steps and data; SageMaker had no machine quota", "no_quota": before.get("no_quota"),
           "evaluation": {k: ev[k] for k in keep}, "registered_model": None,
           "flagged_tenders": flags and flags["flagged"], "drift": flags and flags["drift"],
           "quality_bar": {"min_macro_f1": MIN_MACRO_F1, "must_beat_majority_baseline": True}}
    out.mkdir(exist_ok=True)
    (out / "sagemaker.json").write_text(json.dumps(res, indent=1))
    if flags:
        (out / "miscategorised_tenders.json").write_text(json.dumps(flags, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
