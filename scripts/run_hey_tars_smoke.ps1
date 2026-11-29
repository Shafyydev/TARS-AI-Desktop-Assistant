$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
docker run --rm -it `
  -v "${repoRoot}:/workspace/tars" `
  -w /workspace/tars `
  tars-hey-tars-training:cpu `
  python training/hey_tars/run_smoke.py
