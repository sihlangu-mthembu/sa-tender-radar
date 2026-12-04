#!/usr/bin/env bash
# Deploys the Tender Radar shortlist API to Azure Functions (Flex Consumption plan, Node.js 22).
# Run in Azure Cloud Shell (Bash):  bash sa-tender-radar/cloud/azure-functions/deploy.sh
# Safe to re-run: it reuses the same resource group, storage account and function app.
set -euo pipefail
cd "$(dirname "$0")"
SUB=$(az account show --query id -o tsv)
SUFFIX=$(echo -n "$SUB" | md5sum | cut -c1-8)
RG=tender-radar-rg
APP="tender-radar-$SUFFIX"
STORE="tenderradar$SUFFIX"
PREFERRED="southafricanorth westeurope northeurope uksouth swedencentral francecentral germanywestcentral eastus eastus2 centralus westus2 uaenorth centralindia"
# Azure for Students limits which regions you can use (an "allowed locations" policy). Read that list if present.
ALLOWED=$(az policy assignment list --query "[].parameters.listOfAllowedLocations.value[]" -o tsv 2>/dev/null | tr 'A-Z' 'a-z' | tr -d ' ' | sort -u | tr '\n' ' ')
if [ -z "${REGIONS:-}" ]; then
  if [ -n "$ALLOWED" ]; then
    echo "Your subscription allows these regions: $ALLOWED"
    REGIONS=""; for r in $PREFERRED; do case " $ALLOWED " in *" $r "*) REGIONS="$REGIONS $r";; esac; done
    for r in $ALLOWED; do case " $REGIONS " in *" $r "*) ;; *) REGIONS="$REGIONS $r";; esac; done
  else
    REGIONS="$PREFERRED"
  fi
fi
why() { grep -o '"message": *"[^"]*' /tmp/tr_err | head -1 | cut -c1-300 || true; tail -2 /tmp/tr_err | cut -c1-300; }

echo "Subscription: $(az account show --query name -o tsv)"
for ns in Microsoft.Web Microsoft.Storage; do az provider register --namespace "$ns" --wait >/dev/null; done

if az functionapp show -g "$RG" -n "$APP" >/dev/null 2>&1; then
  echo "Function app $APP already exists: redeploying code only."
else
  for REGION in $REGIONS; do
    echo "Trying region $REGION ..."
    az group create -n "$RG" -l "$REGION" -o none 2>/dev/null || true
    if ! az storage account create -n "$STORE" -g "$RG" -l "$REGION" --sku Standard_LRS --allow-blob-public-access false -o none 2>/tmp/tr_err; then
      echo "  storage failed here:"; why; continue
    fi
    if az functionapp create -n "$APP" -g "$RG" --storage-account "$STORE" --flexconsumption-location "$REGION" \
         --runtime node --runtime-version 22 --disable-app-insights true -o none 2>/tmp/tr_err; then
      echo "  created $APP in $REGION"; break
    fi
    echo "  function app failed here:"; why
    az storage account delete -n "$STORE" -g "$RG" --yes -o none || true
  done
  az functionapp show -g "$RG" -n "$APP" >/dev/null 2>&1 || { echo "No region worked. Set REGIONS='...' to regions your subscription allows."; exit 1; }
fi

# Package: shared core + function code + production dependencies
rm -rf src/core && cp -r ../core src/core
npm install --omit=dev --no-audit --no-fund --silent
rm -f /tmp/tender-radar-azure.zip && zip -qr /tmp/tender-radar-azure.zip host.json package.json src node_modules
az functionapp deployment source config-zip -g "$RG" -n "$APP" --src /tmp/tender-radar-azure.zip -o none

HOST=$(az functionapp show -g "$RG" -n "$APP" --query "properties.defaultHostName || defaultHostName || hostNames[0]" -o tsv)
URL="https://$HOST/api/shortlist?industries=ICT%20%26%20Software&provinces=Gauteng&days=1&size=5"
echo "Testing $URL (the first call can take a minute) ..."
sleep 20
curl -s --max-time 280 "$URL" | head -c 600 || true; echo
echo
echo "DONE. Tender Radar API on Azure: https://$HOST/api/shortlist"
