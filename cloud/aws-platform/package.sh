#!/usr/bin/env bash
# Builds the dashboard and zips it with the API code. Output: build/tender-radar.zip
set -euo pipefail
cd "$(dirname "$0")/../.."
A=cloud/aws-platform
rm -rf $A/src/core $A/src/site && cp -r cloud/core $A/src/core
(cd dashboard && npm ci --silent --no-audit --no-fund && VITE_SHORTLIST_URL=/shortlist VITE_HISTORY_URL=/history npx vite build --logLevel warn)
cp -r dashboard/dist $A/src/site
mkdir -p build && rm -f build/tender-radar.zip
python3 - <<'PY'
import pathlib, zipfile
root = pathlib.Path("cloud/aws-platform/src")
with zipfile.ZipFile("build/tender-radar.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(p for p in root.rglob("*") if p.is_file()):
        z.writestr(zipfile.ZipInfo(str(f.relative_to(root))), f.read_bytes(), zipfile.ZIP_DEFLATED)
print("files:", len(z.namelist()))
PY
