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

URL=$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='ShortlistUrl'].OutputValue" --output text)
TEST="${URL}?industries=ICT%20%26%20Software&provinces=Gauteng&days=1&size=5"
code=$(curl -s -o /tmp/tr_out.json -w '%{http_code}' --max-time 290 "$TEST" || true)
if [ "$code" = "403" ]; then
  # Newer accounts need an explicit InvokeFunction grant for public function URLs.
  aws lambda add-permission --function-name tender-radar-shortlist --region "$REGION" --statement-id PublicInvokeViaUrl \
    --action lambda:InvokeFunction --principal '*' --invoked-via-function-url >/dev/null 2>&1 || true
  sleep 5
  code=$(curl -s -o /tmp/tr_out.json -w '%{http_code}' --max-time 290 "$TEST" || true)
fi
echo "HTTP $code"; head -c 600 /tmp/tr_out.json; echo
echo
echo "DONE. Tender Radar API on AWS: $URL"
