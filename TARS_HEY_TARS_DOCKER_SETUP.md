# Hey TARS Docker Training (CPU smoke test)

This setup trains a small custom "Hey TARS" openWakeWord model in an isolated
Python 3.10 Linux container. It does not modify Colab's or the host's Python.

## Prerequisites (Windows)
1. Install WSL2.
2. Install Docker Desktop and enable WSL2 backend.
3. Start Docker Desktop and confirm `docker info` succeeds.
4. Clone this repository and check out `feat/bedrock-claude`.

## Build
From the repository root:

```powershell
.\scripts\build_hey_tars_docker.ps1
```

or:

```bash
./scripts/build_hey_tars_docker.sh
```

## Run CPU smoke test
```powershell
.\scripts\run_hey_tars_smoke.ps1
```

The smoke test performs, in order:
1. Synthetic positive and adversarial negative clip generation.
2. Audio augmentation and openWakeWord feature generation.
3. Short model training.
4. ONNX export to `training/hey_tars/output/hey_tars.onnx`.
5. Positive and negative inference with recall and false-positive metrics.

Metrics are written to `training/hey_tars/smoke_metrics.json`.

## Use the trained model
1. Copy `training/hey_tars/output/hey_tars.onnx` to `models/hey_tars.onnx`.
2. Set `TARS_WAKE_WORD_MODEL=models/hey_tars.onnx`.
3. Start TARS with `python main.py`.

Manual activation remains available as a fallback if no custom model is present.

## Notes
- `training/hey_tars/output/`, `*.onnx`, and `*.tflite` are ignored by Git.
- Full training should use the larger config values from `hey_tars_training.ipynb`,
  not the smoke-test config.
- This environment is CPU-only for reproducibility. GPU training can be enabled
  later by changing the base image and PyTorch wheel index.
