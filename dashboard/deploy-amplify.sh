#!/usr/bin/env bash
# Builds the dashboard against the live Lambda URLs and publishes it on AWS Amplify Hosting (manual deploy, no Git
# connection needed). Run in AWS CloudShell after cloud/aws-lambda/deploy.sh:
#   bash sa-tender-radar/dashboard/deploy-amplify.sh
set -euo pipefail
cd "$(dirname "$0")"
REGION="${AWS_REGION:-eu-north-1}"
out() { aws cloudformation describe-stacks --stack-name tender-radar --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
export VITE_SHORTLIST_URL=$(out ShortlistUrl) VITE_HISTORY_URL=$(out HistoryUrl)
# Tender Q&A is a separate stack; the Ask panel appears only once it is deployed.
export VITE_ASK_URL=$(aws cloudformation describe-stacks --stack-name tender-qa --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='AskUrl'].OutputValue" --output text 2>/dev/null || true)
[ "$VITE_ASK_URL" = "None" ] && VITE_ASK_URL=""
echo "APIs: $VITE_SHORTLIST_URL  $VITE_HISTORY_URL  ${VITE_ASK_URL:-(no Q&A yet)}"
npm install --silent --no-audit --no-fund
npx vite build
(cd dist && rm -f ../site.zip && zip -qr ../site.zip .)

APP_ID=$(aws amplify list-apps --region "$REGION" --query "apps[?name=='tender-radar-dashboard'].appId" --output text)
if [ -z "$APP_ID" ] || [ "$APP_ID" = "None" ]; then
  APP_ID=$(aws amplify create-app --region "$REGION" --name tender-radar-dashboard --platform WEB --query app.appId --output text)
  echo "Created Amplify app $APP_ID"
fi
aws amplify get-branch --region "$REGION" --app-id "$APP_ID" --branch-name main >/dev/null 2>&1 || \
  aws amplify create-branch --region "$REGION" --app-id "$APP_ID" --branch-name main >/dev/null
read -r JOB URL < <(aws amplify create-deployment --region "$REGION" --app-id "$APP_ID" --branch-name main \
  --query "[jobId, zipUploadUrl]" --output text)
curl -s --fail -T site.zip "$URL" >/dev/null
aws amplify start-deployment --region "$REGION" --app-id "$APP_ID" --branch-name main --job-id "$JOB" >/dev/null
for i in $(seq 1 30); do
  S=$(aws amplify get-job --region "$REGION" --app-id "$APP_ID" --branch-name main --job-id "$JOB" --query job.summary.status --output text)
  [ "$S" = "SUCCEED" ] || [ "$S" = "FAILED" ] && break; sleep 5
done
echo "Deployment: $S"
echo "DONE. Dashboard: https://main.$APP_ID.amplifyapp.com"
