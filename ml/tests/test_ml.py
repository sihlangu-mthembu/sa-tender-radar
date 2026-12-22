"""The four pipeline steps, run on small made-up data exactly as SageMaker runs them."""
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

ML = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ML))
from export import build, to_csv  # noqa: E402

WORDS = {"goods": "supply and delivery of laptops tyres stationery uniforms", "services": "cleaning guarding catering maintenance of lifts",
         "works": "construction of road bridge reservoir classrooms paving"}


def items(n=400, flip=0.0, seed=1):
    r = random.Random(seed)
    out = []
    for k in range(n):
        true = r.choice(list(WORDS))
        said = r.choice(list(WORDS)) if r.random() < flip else true
        out.append({"ocid": f"o{k}", "day": f"2026-{10 + k // 134:02d}-{1 + k % 134 // 5:02d}", "title": f"{' '.join(r.sample(WORDS[true].split(), 4))} {k}",
                    "description": "for the municipality", "buyer": f"Buyer {r.randrange(30)}", "buyer_category": said, "notice_type": "Tender"})
    return out


def test_labels_are_the_buyers_own_and_letters_repeats_and_the_run_record_are_left_out():
    rows = items()
    rows += [{**rows[0], "ocid": "letter", "notice_type": "Award or regret"}, {"day": "run", "ocid": "latest"},
             {**rows[0], "ocid": "again", "day": "2026-12-30"}, {**rows[1], "ocid": "rule", "buyer_category": "", "procurement_category": "Consultancy"}]
    train, test, score, stats = build(rows)
    ids = {r["ocid"] for r in train + test}
    assert not ids & {"letter", "latest", "again", "rule"} and {r["label"] for r in train} == set(WORDS)
    assert max(r["day"] for r in train) < min(r["day"] for r in test), "never train on the future"
    assert stats["repeats_removed_from_test"] == 1 and score == test


def run(tmp_path, rows):
    train, test, score, _ = build(rows)
    for name, part in (("train", train), ("test", test), ("score", score)):
        (tmp_path / name).mkdir(); (tmp_path / name / f"{name}.csv").write_bytes(to_csv(part))
    (tmp_path / "lib").mkdir(); shutil.copy(ML / "code" / "train.py", tmp_path / "lib")
    env = {**os.environ, "ML_BASE": str(tmp_path)}
    subprocess.run([sys.executable, ML / "code" / "train_in_processing.py"], env=env, check=True)
    (tmp_path / "model").mkdir(); shutil.copy(tmp_path / "model_out" / "model.tar.gz", tmp_path / "model")
    for step in ("evaluate.py", "score.py"):
        subprocess.run([sys.executable, ML / "code" / step], env=env, check=True)
    return json.loads((tmp_path / "evaluation/evaluation.json").read_text()), json.loads((tmp_path / "flags/flags.json").read_text())


def test_learnable_text_passes_and_is_steady(tmp_path):
    ev, fl = run(tmp_path, items())
    assert ev["metrics"]["macro_f1"] > 0.95 and len(ev["model_comparison"]) == 4 and ev["macro_f1_95"][0] <= ev["metrics"]["macro_f1"]
    assert fl["drift"]["verdict"] == "steady"


def test_random_labels_do_not_look_like_skill(tmp_path):
    ev, _ = run(tmp_path, items(flip=1.0))
    assert ev["metrics"]["macro_f1"] < 0.5, "random labels must fail the 0.5 gate"


def test_a_changed_feed_is_called_drift(tmp_path):
    rows = items()
    for r in rows:
        if r["day"] >= "2026-12-05":
            r.update(title="zonke umsebenzi wokwakha indlela " + r["ocid"], buyer_category="works")
    assert run(tmp_path, rows)[1]["drift"]["verdict"] == "retrain and check the feed"


def test_the_run_without_sagemaker_says_so_and_registers_nothing(tmp_path):
    from run_without_sagemaker import main
    train, test, score, _ = build(items())
    for name, part in (("train", train), ("test", test), ("score", score)):
        (tmp_path / "data" / name).mkdir(parents=True); (tmp_path / "data" / name / f"{name}.csv").write_bytes(to_csv(part))
    main("r1", tmp_path / "data", tmp_path / "out")
    r = json.loads((tmp_path / "out/sagemaker.json").read_text())
    assert r["pipeline_status"] == "Succeeded" and "GitHub" in r["ran_on"] and r["registered_model"] is None and r["drift"]
