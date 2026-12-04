#!/usr/bin/env bash
# Rebuilds cloud/core/tender-radar-core.mjs from the Activepieces code step, so all platforms share one classifier.
set -euo pipefail
cd "$(dirname "$0")/.."
npx -y esbuild@0.24 activepieces/fetch-and-classify.ts --format=esm --platform=node --target=node20 \
  --outfile=cloud/core/tender-radar-core.mjs
sed -i 's/^const code = async (inputs) => {$/const code = async (inputs) => {\n  FETCH_ERRORS.length = 0; \/\/ warm cloud instances reuse this module: start each run clean/' cloud/core/tender-radar-core.mjs
sed -i '1i // GENERATED from activepieces/fetch-and-classify.ts by cloud/build-core.sh: edit the .ts file, then rebuild.' cloud/core/tender-radar-core.mjs
