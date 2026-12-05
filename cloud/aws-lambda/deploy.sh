#!/usr/bin/env bash
# Deploys the Tender Radar shortlist API to AWS Lambda with AWS SAM.
# Run in AWS CloudShell:  bash sa-tender-radar/cloud/aws-lambda/deploy.sh
# Safe to re-run: it updates the same CloudFormation stack.
set -euo pipefail
cd "$(dirname "$0")"
REGION="${AWS_REGION:-$(aws configure get region || echo eu-north-1)}"
STACK=tender-radar
echo "Account $(aws sts get-caller-identity --query Account --output text), region $REGION"

rm -rf src/core && cp -r ../core src/core
sam deploy --template-file template.yaml --stack-name "$STACK" --region "$REGION" --resolve-s3 \
  --capabilities CAPABILITY_IAM --no-confirm-changeset --no-fail-on-empty-changeset

out() { aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
URL=$(out ShortlistUrl); HISTORY=$(out HistoryUrl)
# Newer accounts need an explicit InvokeFunction grant for public function URLs.
for fn in tender-radar-shortlist tender-radar-history; do
  aws lambda add-permission --function-name "$fn" --region "$REGION" --statement-id PublicInvokeViaUrl \
    --action lambda:InvokeFunction --principal '*' --invoked-via-function-url >/dev/null 2>&1 || true
done
TEST="${URL}?industries=ICT%20%26%20Software&provinces=Gauteng&days=1&size=5"
sleep 5
code=$(curl -s -o /tmp/tr_out.json -w '%{http_code}' --max-time 290 "$TEST" || true)
echo "Shortlist HTTP $code"; head -c 300 /tmp/tr_out.json; echo

if [ "${SKIP_BACKFILL:-}" != "1" ]; then
  echo "Backfilling the last 7 days of tenders into DynamoDB (a few minutes) ..."
  aws lambda invoke --function-name tender-radar-collector --region "$REGION" --cli-binary-format raw-in-base64-out \
    --cli-read-timeout 900 --payload '{"days_back": 7}' /tmp/collector.json >/dev/null && cat /tmp/collector.json; echo
fi
code=$(curl -s -o /tmp/hist.json -w '%{http_code}' --max-time 60 "${HISTORY}?days=30&limit=3" || true)
echo "History HTTP $code"; head -c 500 /tmp/hist.json; echo
echo
echo "DONE. Tender Radar API on AWS: $URL"
echo "DONE. Tender history API (DynamoDB): $HISTORY"
