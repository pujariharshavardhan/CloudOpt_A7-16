#!/usr/bin/env bash
# Fetch the Bitbrains GWA-T-12 "Rnd" trace (July-September 2013, 500 VMs) as
# redistributed by muse-research-lab/cloud-forecast-data-persistence (MIT).
# Sparse checkout: only bitbrains/201307, 201308, 201309 (+ the root LICENSE)
# are downloaded; the sibling folder bitbrains/1201308 is ignored (spec F1).
# Result: data/bitbrains/{201307,201308,201309}/{1..500}.csv and data/bitbrains/LICENSE
# Skips if the three month folders already hold 500 CSVs each.
# Equivalent Python: python -c "from ml.data import download; download()"
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/muse-research-lab/cloud-forecast-data-persistence}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-$ROOT/data/bitbrains}"
MONTHS=(201307 201308 201309)

complete=1
for m in "${MONTHS[@]}"; do
  n=$(ls "$DEST/$m"/*.csv 2>/dev/null | wc -l || true)
  [ "$n" -eq 500 ] || complete=0
done
if [ "$complete" -eq 1 ]; then
  echo "Bitbrains data already present in $DEST (3 x 500 CSVs) - skipping."
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
echo "Sparse-cloning $REPO_URL ..."
git clone --quiet --filter=blob:none --no-checkout --depth 1 "$REPO_URL" "$TMP/repo"
git -C "$TMP/repo" sparse-checkout set --cone "${MONTHS[@]/#/bitbrains/}"
git -C "$TMP/repo" checkout --quiet

mkdir -p "$DEST"
for m in "${MONTHS[@]}"; do
  rm -rf "${DEST:?}/$m"
  mv "$TMP/repo/bitbrains/$m" "$DEST/$m"
  n=$(ls "$DEST/$m"/*.csv | wc -l)
  echo "  $m: $n CSVs"
  [ "$n" -eq 500 ] || { echo "ERROR: expected 500 CSVs in $m, found $n" >&2; exit 1; }
done
cp "$TMP/repo/LICENSE" "$DEST/LICENSE"
echo "Done: $DEST"
