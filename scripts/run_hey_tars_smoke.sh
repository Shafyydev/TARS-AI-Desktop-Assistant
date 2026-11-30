#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
docker run --rm -it \
  -v "$REPO_ROOT:/workspace/tars" \
  -w /workspace/tars \
  tars-hey-tars-training:cpu \
  python training/hey_tars/run_smoke.py
