# Hey TARS Wake-Word Training Setup

## Prerequisites
- Google account (for Colab)
- ~2-4 hours for training
- No local GPU required (Colab free tier)

## Steps

1. Open `hey_tars_training.ipynb` in Google Colab.
2. Set runtime to GPU: Runtime > Change runtime type > T4 GPU.
3. Run all cells in order (total ~2-4 hours).
4. The notebook will: install dependencies, download datasets, generate 1000 synthetic "Hey TARS" clips via Piper TTS, augment, train, and export `my_custom_model/hey_tars.onnx`.
5. Download `hey_tars.onnx` when training completes.
6. Place the model in `models/hey_tars.onnx` in the TARS project.
7. Set environment variable: `TARS_WAKE_WORD_MODEL=models/hey_tars.onnx`
8. Run TARS: `python main.py`
9. Verify detection by saying "Hey TARS".

## Files
- `hey_tars_training.ipynb` — Colab notebook for training
- `core/wake_word.py` — already supports custom models via `TARS_WAKE_WORD_MODEL`

## Current Status
- Infrastructure ready (openWakeWord integrated, model loading works).
- Default model: `hey_jarvis_v0.1` (for testing only).
- Custom "Hey TARS" model: requires training (notebook provided).
- Manual activation preserved as fallback.

## Notes
- openWakeWord uses synthetic Piper TTS samples for positive data.
- Negative datasets are downloaded automatically by the training notebook.
- Model file is not committed to git (too large).
- No paid services required (Colab free tier + openWakeWord are free).
TARS_HEY_TARS_TRAINING_SETUP.md