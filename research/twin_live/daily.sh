#!/usr/bin/env bash
# The daily run (weekdays, after Asia closes and before New York opens). Recomputes the twin experiment and the
# wallet's prices from real data. Never edits rules.json.
set -euo pipefail
cd "$(dirname "$0")/../.."
python -m research.twin_live.live
python -m research.wallet.export_prices
python -m research.macro.collect || echo "economic calendar failed; keeping the previous macro.json"
# 'why it moved': re-decide any day not yet answered by Jev (cached; falls back to the keyword rules if Jev is off)
TYPESAFE_VIA_PROXY=${TYPESAFE_VIA_PROXY:-1} python -m research.decide.reclassify || echo "reclassify failed; keeping the previous 'why' data"
