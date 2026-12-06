#!/usr/bin/env bash
# Deploys Tender Q&A (LangGraph RAG, pgvector on Amazon RDS) next to the Tender Radar stack.
# Run in AWS CloudShell:  bash sa-tender-radar/cloud/tender-qa/deploy.sh
# First run: asks for your Gemini API key (typed hidden, saved as an encrypted SSM parameter, never printed),
# then creates the database (about 10 minutes). Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"
REGION="${AWS_REGION:-$(aws configure get region || echo eu-north-1)}"
STACK=tender-qa
PARAM=/tender-radar/gemini-api-key
echo "Account $(aws sts get-caller-identity --query Account --output text), region $REGION"

# The key is typed hidden, cleaned of paste artefacts (CloudShell can wrap pastes in invisible escape codes),
# checked with Google, then stored encrypted. Re-enter it with:  RESET_KEY=1 bash .../deploy.sh
if [ "${RESET_KEY:-}" = "1" ] || ! aws ssm get-parameter --name "$PARAM" --region "$REGION" >/dev/null 2>&1; then
  while true; do
    read -rsp "Paste your Gemini API key (hidden), then Enter: " KEY; echo
    KEY=$(printf '%s' "$KEY" | sed $'s/\x1b\\[20[01]~//g' | tr -cd 'A-Za-z0-9._-')
    code=$(curl -s -o /dev/null -w '%{http_code}' -H "x-goog-api-key: $KEY" \
      "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1" || true)
    [ "$code" = "200" ] && break
    echo "Google did not accept that key (HTTP $code, ${#KEY} characters). Copy it again from https://aistudio.google.com/apikey"
  done
  aws ssm put-parameter --name "$PARAM" --type SecureString --value "$KEY" --overwrite --region "$REGION" >/dev/null
  unset KEY; echo "Key accepted by Google and saved encrypted as $PARAM"
fi

VPC=$(aws ec2 describe-vpcs --region "$REGION" --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
[ "$VPC" = "None" ] && { echo "No default VPC in $REGION: create one with 'aws ec2 create-default-vpc' and re-run."; exit 1; }

echo "Packaging Python dependencies for Lambda (Linux x86_64, Python 3.12) ..."
rm -rf build && mkdir build
python3 -m pip install -q --upgrade pip >/dev/null 2>&1 || true
python3 -m pip install -q --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 \
  --only-binary=:all: --target build -r ../../qa/requirements.txt
cp -r ../../qa/tenderqa ../../qa/handlers.py build/
find build -name '__pycache__' -prune -exec rm -rf {} + ; rm -rf build/*/tests
echo "Package: $(du -sh build | cut -f1) (Lambda limit 250M)"

echo "Deploying (the first run creates the RDS database and takes about 10 minutes) ..."
sam deploy --template-file template.yaml --stack-name "$STACK" --region "$REGION" --resolve-s3 \
  --capabilities CAPABILITY_IAM --no-confirm-changeset --no-fail-on-empty-changeset \
  --parameter-overrides "VpcId=$VPC"

ASK=$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='AskUrl'].OutputValue" --output text)
aws lambda add-permission --function-name tender-qa-ask --region "$REGION" --statement-id PublicInvokeViaUrl \
  --action lambda:InvokeFunction --principal '*' --invoked-via-function-url >/dev/null 2>&1 || true

echo "What the scheduled reader did in the last 8 hours:"
aws logs tail /aws/lambda/tender-qa-ingest --region "$REGION" --since 8h --format short 2>/dev/null \
  | grep -E "reading|docs=|could not|skipped|timed out|Error|quota|REPORT" | cut -c1-200 | tail -25 || true
echo
if [ "${SKIP_INGEST:-}" != "1" ]; then
  echo "Reading the last 3 days of tender documents into the index (up to 15 minutes) ..."
  aws lambda invoke --function-name tender-qa-ingest --region "$REGION" --cli-binary-format raw-in-base64-out \
    --cli-read-timeout 900 --payload '{"days_back": 7, "max_tenders": 25}' /tmp/qa_ingest.json >/dev/null \
    && cat /tmp/qa_ingest.json; echo
fi
sleep 3
echo "Test question:"
curl -s --max-time 60 -X POST "$ASK" -H 'content-type: application/json' \
  -d '{"question":"Which tenders need a CIDB grade and what grade?"}' | head -c 700; echo
echo
echo "DONE. Tender Q&A API: $ASK"
