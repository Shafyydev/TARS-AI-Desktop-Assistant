$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
docker build -f "$repoRoot/training/hey_tars/Dockerfile" -t tars-hey-tars-training:cpu "$repoRoot"
