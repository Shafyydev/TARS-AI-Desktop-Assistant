#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
docker build -f "$REPO_ROOT/training/hey_tars/Dockerfile" -t tars-hey-tars-training:cpu "$REPO_ROOT"
