#!/usr/bin/env bash
# One-off setup so GitHub Actions can run Terraform, Bedrock and SageMaker for this repo with no stored AWS keys.
# Run in AWS CloudShell (any region):  bash sa-tender-radar/aws/bootstrap.sh
#
# Creates, or updates if they exist:
#   1. GitHub's OpenID Connect identity provider (shared with other repos; created only if missing)
#   2. IAM role tender-radar-aws-github that ONLY this repository can assume, scoped to this project's resources
#   3. An S3 bucket for Terraform state
#   4. An SSM parameter holding the email address for the AWS budget alarm (typed here, never stored in the repo)
# Safe to re-run.
set -euo pipefail
REPO="sihlangu-mthembu/sa-tender-radar"
REPO_WITH_IDS="sihlangu-mthembu@214540732/sa-tender-radar@1465433868"
REGION="eu-north-1"     # the only region this AWS organisation allows for S3, S3 Vectors and SageMaker
ROLE=tender-radar-aws-github
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
PROVIDER="arn:aws:iam::$ACCOUNT:oidc-provider/token.actions.githubusercontent.com"
STATE_BUCKET="tender-radar-tfstate-$ACCOUNT"

if ! aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$PROVIDER" >/dev/null 2>&1; then
  aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1 >/dev/null
  echo "Created GitHub OIDC provider"
fi

cat > /tmp/trust.json <<JSON
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Federated": "$PROVIDER"},
  "Action": "sts:AssumeRoleWithWebIdentity",
  "Condition": {"StringEquals": {"token.actions.githubusercontent.com:aud": "sts.amazonaws.com"},
                "StringLike": {"token.actions.githubusercontent.com:sub": ["repo:$REPO:*", "repo:$REPO_WITH_IDS:*"]}}}]}
JSON

# Scoped to this project: names start with tender-radar, the existing tenders table is read-only.
cat > /tmp/policy.json <<JSON
{"Version": "2012-10-17", "Statement": [
 {"Sid": "TerraformState", "Effect": "Allow", "Action": ["s3:*"],
  "Resource": ["arn:aws:s3:::$STATE_BUCKET", "arn:aws:s3:::$STATE_BUCKET/*",
               "arn:aws:s3:::tender-radar-*", "arn:aws:s3:::tender-radar-*/*"]},
 {"Sid": "ProjectRoles", "Effect": "Allow",
  "Action": ["iam:CreateRole", "iam:DeleteRole", "iam:GetRole", "iam:TagRole", "iam:UntagRole", "iam:UpdateRole",
             "iam:PutRolePolicy", "iam:GetRolePolicy", "iam:DeleteRolePolicy", "iam:ListRolePolicies",
             "iam:ListAttachedRolePolicies", "iam:AttachRolePolicy", "iam:DetachRolePolicy", "iam:ListInstanceProfilesForRole",
             "iam:UpdateAssumeRolePolicy", "iam:PassRole"],
  "Resource": "arn:aws:iam::$ACCOUNT:role/tender-radar-*"},
 {"Sid": "ProjectLambda", "Effect": "Allow", "Action": ["lambda:*"],
  "Resource": "arn:aws:lambda:$REGION:$ACCOUNT:function:tender-radar-*"},
 {"Sid": "Logs", "Effect": "Allow", "Action": ["logs:*"], "Resource": "*"},
 {"Sid": "Bedrock", "Effect": "Allow",
  "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:Converse", "bedrock:ConverseStream",
             "bedrock:GetInferenceProfile", "bedrock:ListInferenceProfiles", "bedrock:GetFoundationModel"],
  "Resource": "*"},
 {"Sid": "VectorStore", "Effect": "Allow", "Action": ["s3vectors:*"], "Resource": "*"},
 {"Sid": "SageMaker", "Effect": "Allow", "Action": ["sagemaker:*"], "Resource": "*"},
 {"Sid": "Budget", "Effect": "Allow", "Action": ["budgets:*"], "Resource": "*"},
 {"Sid": "ReadBudgetEmail", "Effect": "Allow", "Action": ["ssm:GetParameter", "ssm:GetParameters"],
  "Resource": "arn:aws:ssm:*:$ACCOUNT:parameter/tender-radar/*"},
 {"Sid": "ReadTenders", "Effect": "Allow", "Action": ["dynamodb:Scan", "dynamodb:Query", "dynamodb:GetItem", "dynamodb:DescribeTable"],
  "Resource": "arn:aws:dynamodb:*:$ACCOUNT:table/tender-radar-tenders"},
 {"Sid": "Guardrails", "Effect": "Allow",
  "Action": ["bedrock:CreateGuardrail", "bedrock:UpdateGuardrail", "bedrock:DeleteGuardrail", "bedrock:GetGuardrail",
             "bedrock:ListGuardrails", "bedrock:CreateGuardrailVersion", "bedrock:ApplyGuardrail",
             "bedrock:TagResource", "bedrock:UntagResource", "bedrock:ListTagsForResource"], "Resource": "*"},
 {"Sid": "KnowledgeBases", "Effect": "Allow",
  "Action": ["bedrock:*KnowledgeBase*", "bedrock:*DataSource*", "bedrock:*IngestionJob*", "bedrock:Retrieve",
             "bedrock:RetrieveAndGenerate"], "Resource": "*"},
 {"Sid": "ReadScannedPdfs", "Effect": "Allow", "Action": ["textract:DetectDocumentText", "textract:AnalyzeDocument"], "Resource": "*"},
 {"Sid": "Monitoring", "Effect": "Allow",
  "Action": ["cloudwatch:PutMetricAlarm", "cloudwatch:DeleteAlarms", "cloudwatch:DescribeAlarms", "cloudwatch:PutDashboard",
             "cloudwatch:GetDashboard", "cloudwatch:DeleteDashboards", "cloudwatch:ListDashboards",
             "cloudwatch:ListTagsForResource", "cloudwatch:TagResource", "cloudwatch:GetMetricData"], "Resource": "*"},
 {"Sid": "Identity", "Effect": "Allow", "Action": ["sts:GetCallerIdentity", "iam:ListRoles"], "Resource": "*"}]}
JSON

if aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name "$ROLE" --policy-document file:///tmp/trust.json
else
  aws iam create-role --role-name "$ROLE" --assume-role-policy-document file:///tmp/trust.json \
    --description "GitHub Actions for $REPO: Terraform, Bedrock and SageMaker for this project only" >/dev/null
fi
aws iam put-role-policy --role-name "$ROLE" --policy-name tender-radar-project --policy-document file:///tmp/policy.json

if ! aws s3api head-bucket --bucket "$STATE_BUCKET" 2>/dev/null; then
  aws s3api create-bucket --bucket "$STATE_BUCKET" --region "$REGION" \
    --create-bucket-configuration LocationConstraint="$REGION" >/dev/null
  aws s3api put-bucket-versioning --bucket "$STATE_BUCKET" --versioning-configuration Status=Enabled
  aws s3api put-public-access-block --bucket "$STATE_BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  echo "Created Terraform state bucket $STATE_BUCKET"
fi

if ! aws ssm get-parameter --region "$REGION" --name /tender-radar/budget-email >/dev/null 2>&1; then
  read -r -p "Email address for AWS budget alerts: " EMAIL
  aws ssm put-parameter --region "$REGION" --name /tender-radar/budget-email --type String --value "$EMAIL" >/dev/null
fi

echo "Checking Bedrock access in $REGION ..."
aws bedrock-runtime converse --region "$REGION" --model-id eu.amazon.nova-lite-v1:0 \
  --messages '[{"role":"user","content":[{"text":"Reply with the word OK"}]}]' \
  --query 'output.message.content[0].text' --output text || echo "Nova test failed: send a screenshot"
aws bedrock-runtime invoke-model --region "$REGION" --model-id amazon.titan-embed-text-v2:0 \
  --body "$(printf '%s' '{"inputText":"test","dimensions":256}' | base64 -w0)" /tmp/emb.json >/dev/null \
  && echo "Titan embeddings OK" || echo "Titan embeddings test failed: send a screenshot"
echo "DONE. Role: arn:aws:iam::$ACCOUNT:role/$ROLE   State bucket: $STATE_BUCKET"

# Second project, same account: onboard-desk gets its own role, scoped to onboard-desk-* resources.
bash "$(dirname "$0")/bootstrap-onboard-desk.sh"
