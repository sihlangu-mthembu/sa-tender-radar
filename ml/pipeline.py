"""SageMaker Pipeline (new account, December 2026): train -> evaluate -> gate -> register (model registry) -> score recent tenders.

    Train (sklearn container) ─► Evaluate on newest tenders ─► Gate: macro F1 >= 0.5 and beats the majority baseline
                                                                   ├─ pass ─► Register (PendingManualApproval) ─► Score recent tenders
                                                                   └─ fail ─► Fail step (nothing registered)

Run from GitHub Actions: python ml/pipeline.py <ml_bucket> <sagemaker_role_arn> <run_id>
Writes results/sagemaker.json and results/miscategorised_tenders.json.
"""
import json
import os
import sys
import time

import boto3
from sagemaker.inputs import TrainingInput
from sagemaker.model_metrics import MetricsSource, ModelMetrics
from sagemaker.processing import ProcessingInput, ProcessingOutput
from sagemaker.sklearn.estimator import SKLearn
from sagemaker.sklearn.model import SKLearnModel
from sagemaker.sklearn.processing import SKLearnProcessor
from sagemaker.workflow.condition_step import ConditionStep
from sagemaker.workflow.conditions import ConditionGreaterThan, ConditionGreaterThanOrEqualTo
from sagemaker.workflow.fail_step import FailStep
from sagemaker.workflow.functions import Join, JsonGet
from sagemaker.workflow.model_step import ModelStep
from sagemaker.workflow.parameters import ParameterString
from sagemaker.workflow.pipeline import Pipeline
from sagemaker.workflow.pipeline_context import PipelineSession
from sagemaker.workflow.properties import PropertyFile
from sagemaker.workflow.steps import ProcessingStep, TrainingStep

BUCKET, ROLE, RUN_ID = sys.argv[1], sys.argv[2], sys.argv[3]
REGION = os.environ.get("AWS_REGION", "eu-north-1")
GROUP = os.environ.get("MODEL_PACKAGE_GROUP", "ai-tender-radar-category")
MIN_MACRO_F1 = float(os.environ.get("MIN_MACRO_F1", "0.5"))
SK = "1.2-1"
CODE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "code")

def pick_instance(kind, candidates):
    """New accounts start with a quota of 0 for many SageMaker instance types, and the quota only shows when a job is
    created. So: create a tiny job on each candidate, keep the first that the quota accepts, stop it at once."""
    from sagemaker import image_uris
    sm = boto3.client("sagemaker", region_name=REGION)
    image = image_uris.retrieve("sklearn", REGION, SK)
    tried = []
    for itype in candidates:
        name = f"tr-probe-{kind[:4]}-{itype.replace('ml.', '').replace('.', '-')}-{int(time.time())}"[:63]
        try:
            if kind == "training":
                sm.create_training_job(
                    TrainingJobName=name, RoleArn=ROLE,
                    AlgorithmSpecification={"TrainingImage": image, "TrainingInputMode": "File"},
                    OutputDataConfig={"S3OutputPath": f"s3://{BUCKET}/probe"},
                    ResourceConfig={"InstanceType": itype, "InstanceCount": 1, "VolumeSizeInGB": 5},
                    StoppingCondition={"MaxRuntimeInSeconds": 60})
                sm.stop_training_job(TrainingJobName=name)
            else:
                sm.create_processing_job(
                    ProcessingJobName=name, RoleArn=ROLE,
                    AppSpecification={"ImageUri": image, "ContainerEntrypoint": ["true"]},
                    ProcessingResources={"ClusterConfig": {"InstanceType": itype, "InstanceCount": 1, "VolumeSizeInGB": 5}},
                    StoppingCondition={"MaxRuntimeInSeconds": 60})
                sm.stop_processing_job(ProcessingJobName=name)
            print(f"{kind}: using {itype} (quota available); not available: {tried}", flush=True)
            return itype, tried
        except sm.exceptions.ResourceLimitExceeded:
            tried.append(itype)
        except Exception as e:
            if "limit" in str(e).lower() or "quota" in str(e).lower():
                tried.append(itype)
                continue
            # e.g. a type this job kind does not offer: skip it
            print(f"{kind} probe on {itype}: {type(e).__name__}: {str(e)[:160]}", flush=True)
            continue
    print(f"{kind}: no candidate instance type has quota in {REGION}: {tried}", flush=True)
    return None, tried


TRAIN_TYPES = ["ml.m5.large", "ml.m5.xlarge", "ml.m4.xlarge", "ml.c5.xlarge", "ml.t3.medium", "ml.t3.large", "ml.m6i.large",
               "ml.m7i.large", "ml.c7i.large", "ml.r5.large", "ml.c6i.xlarge", "ml.m5.2xlarge", "ml.c4.xlarge"]
PROC_TYPES = ["ml.t3.medium", "ml.t3.large", "ml.m5.large", "ml.m5.xlarge", "ml.c5.xlarge", "ml.m4.xlarge"]
TRAIN_INSTANCE, TRAIN_NO_QUOTA = pick_instance("training", TRAIN_TYPES)
PROC_INSTANCE, PROC_NO_QUOTA = pick_instance("processing", PROC_TYPES)
if not PROC_INSTANCE:
    os.makedirs("results", exist_ok=True)
    json.dump({"run_id": RUN_ID, "pipeline_status": "NotStarted",
               "reason": "No SageMaker instance quota in this account for the candidate types",
               "no_quota": {"training": TRAIN_NO_QUOTA, "processing": PROC_NO_QUOTA}, "region": REGION},
              open("results/sagemaker.json", "w"), indent=1)
    sys.exit(3)      # the workflow then runs the same steps without SageMaker

session = PipelineSession(boto_session=boto3.Session(region_name=REGION), default_bucket=BUCKET,
                          default_bucket_prefix="sagemaker")
run_uri = ParameterString(name="RunUri")
data = lambda name: Join(on="/", values=[run_uri, "data", name])  # noqa: E731

proc = SKLearnProcessor(framework_version=SK, role=ROLE, instance_type=PROC_INSTANCE, instance_count=1,
                        sagemaker_session=session, max_runtime_in_seconds=1200)
if TRAIN_INSTANCE:
    est = SKLearn(entry_point="train.py", source_dir=CODE, framework_version=SK, py_version="py3", role=ROLE,
                  instance_type=TRAIN_INSTANCE, instance_count=1, sagemaker_session=session,
                  output_path=f"s3://{BUCKET}/models", max_run=1800)
    step_train = TrainingStep(name="Train", step_args=est.fit({"train": TrainingInput(data("train"), content_type="text/csv")}))
    model_uri = step_train.properties.ModelArtifacts.S3ModelArtifacts
    TRAINED_IN = f"training job ({TRAIN_INSTANCE})"
else:
    # No training-instance quota: train in a processing job (same code), output in the training-job layout.
    tproc = SKLearnProcessor(framework_version=SK, role=ROLE, instance_type=PROC_INSTANCE, instance_count=1,
                             sagemaker_session=session, max_runtime_in_seconds=1800)
    step_train = ProcessingStep(
        name="Train",
        step_args=tproc.run(code=os.path.join(CODE, "train_in_processing.py"),
                            inputs=[ProcessingInput(data("train"), "/opt/ml/processing/train"),
                                    ProcessingInput(os.path.join(CODE, "train.py"), "/opt/ml/processing/lib")],
                            outputs=[ProcessingOutput(output_name="model", source="/opt/ml/processing/model_out",
                                                      destination=Join(on="/", values=[run_uri, "model"]))]))
    model_uri = Join(on="/", values=[run_uri, "model", "model.tar.gz"])
    TRAINED_IN = f"processing job ({PROC_INSTANCE}); no training-instance quota"

report = PropertyFile(name="Evaluation", output_name="evaluation", path="evaluation.json")
step_eval = ProcessingStep(
    name="Evaluate",
    step_args=proc.run(code=os.path.join(CODE, "evaluate.py"),
                       inputs=[ProcessingInput(model_uri, "/opt/ml/processing/model"),
                               ProcessingInput(os.path.join(CODE, "train.py"), "/opt/ml/processing/lib"),
                               ProcessingInput(data("train"), "/opt/ml/processing/train"),
                               ProcessingInput(data("test"), "/opt/ml/processing/test")],
                       outputs=[ProcessingOutput(output_name="evaluation", source="/opt/ml/processing/evaluation",
                                                 destination=Join(on="/", values=[run_uri, "evaluation"]))]),
    property_files=[report], depends_on=[step_train])

metrics = ModelMetrics(model_statistics=MetricsSource(
    s3_uri=Join(on="/", values=[run_uri, "evaluation", "evaluation.json"]), content_type="application/json"))
model = SKLearnModel(model_data=model_uri, role=ROLE, entry_point="train.py", source_dir=CODE, framework_version=SK,
                     py_version="py3", sagemaker_session=session)
step_register = ModelStep(name="Register", step_args=model.register(
    content_types=["application/json"], response_types=["application/json"],
    inference_instances=["ml.t2.medium", "ml.m5.large"], transform_instances=["ml.m5.large"],
    model_package_group_name=GROUP, approval_status="PendingManualApproval", model_metrics=metrics,
    description=f"run {RUN_ID}"))
step_score = ProcessingStep(
    name="ScoreRecentTenders",
    step_args=proc.run(code=os.path.join(CODE, "score.py"),
                       inputs=[ProcessingInput(model_uri, "/opt/ml/processing/model"),
                               ProcessingInput(os.path.join(CODE, "train.py"), "/opt/ml/processing/lib"),
                               ProcessingInput(data("train"), "/opt/ml/processing/train"),
                               ProcessingInput(data("score"), "/opt/ml/processing/score")],
                       outputs=[ProcessingOutput(output_name="flags", source="/opt/ml/processing/flags",
                                                 destination=Join(on="/", values=[run_uri, "flags"]))]),
    depends_on=[step_register])
gate = ConditionStep(
    name="QualityGate",
    conditions=[ConditionGreaterThanOrEqualTo(JsonGet(step_name=step_eval.name, property_file=report,
                                                      json_path="metrics.macro_f1"), MIN_MACRO_F1),
                ConditionGreaterThan(JsonGet(step_name=step_eval.name, property_file=report,
                                             json_path="metrics.lift_over_baseline"), 0.0)],
    if_steps=[step_register, step_score],
    else_steps=[FailStep(name="BelowQualityBar",
                         error_message=f"Macro F1 below {MIN_MACRO_F1} or no better than always guessing the commonest "
                                       f"category: the model was not registered.")])

pipeline = Pipeline(name="ai-tender-radar-category", parameters=[run_uri],
                    steps=[step_train, step_eval, gate], sagemaker_session=session)

if __name__ == "__main__":
    sm0 = boto3.client("sagemaker", region_name=REGION)
    try:
        sm0.describe_model_package_group(ModelPackageGroupName=GROUP)
    except sm0.exceptions.ClientError:
        sm0.create_model_package_group(ModelPackageGroupName=GROUP, ModelPackageGroupDescription="Tender category from its text; "
                                       "a version is added only if it passes the gate, and a person approves it")
    pipeline.upsert(role_arn=ROLE, description="Tender category model: train, evaluate, gate, register, score")
    uri = f"s3://{BUCKET}/runs/{RUN_ID}"
    execution = pipeline.start(parameters={"RunUri": uri})
    print("started", execution.arn)
    try:
        execution.wait(delay=30, max_attempts=100)
    except Exception as e:
        print("pipeline did not succeed:", type(e).__name__)
    desc = execution.describe()
    steps = [{"step": s["StepName"], "status": s["StepStatus"], "reason": s.get("FailureReason", "")[:300],
              "seconds": round((s["EndTime"] - s["StartTime"]).total_seconds()) if s.get("EndTime") else None}
             for s in execution.list_steps()]
    s3 = boto3.client("s3", region_name=REGION)

    def fetch(key):
        try:
            return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
        except Exception:
            return None

    evaluation = fetch(f"runs/{RUN_ID}/evaluation/evaluation.json")
    flags = fetch(f"runs/{RUN_ID}/flags/flags.json")
    sm = boto3.client("sagemaker", region_name=REGION)
    pkgs = sm.list_model_packages(ModelPackageGroupName=GROUP, SortBy="CreationTime", SortOrder="Descending",
                                  MaxResults=1).get("ModelPackageSummaryList", [])
    out = {"run_id": RUN_ID, "pipeline_status": desc["PipelineExecutionStatus"], "steps": list(reversed(steps)),
           "evaluation": {k: evaluation[k] for k in ("metrics", "macro_f1_95", "model_comparison", "new_buyers", "test_rows", "train_rows", "majority_class", "top_confusions")}
           if evaluation else None,
           "registered_model": {"arn": pkgs[0]["ModelPackageArn"], "status": pkgs[0]["ModelApprovalStatus"]} if pkgs else None,
           "flagged_tenders": flags["flagged"] if flags else None, "drift": flags.get("drift") if flags else None, "quality_bar": {"min_macro_f1": MIN_MACRO_F1,
                                                                                    "must_beat_majority_baseline": True},
           "trained_in": TRAINED_IN, "instances": {"training": TRAIN_INSTANCE, "processing": PROC_INSTANCE,
                         "no_quota": {"training": TRAIN_NO_QUOTA, "processing": PROC_NO_QUOTA}}, "region": REGION}
    os.makedirs("results", exist_ok=True)
    json.dump(out, open("results/sagemaker.json", "w"), indent=1, default=str)
    if flags:
        json.dump(flags, open("results/miscategorised_tenders.json", "w"), indent=1)
    print(json.dumps(out, indent=1, default=str))
