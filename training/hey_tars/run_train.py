#!/usr/bin/env python3
import sys

sys.path.insert(0, "/opt/openwakeword")

TRAIN_PATH = "/opt/openwakeword/openwakeword/train.py"

with open(TRAIN_PATH, "r", encoding="utf-8") as f:
    source_lines = f.readlines()

filtered = []
skip = False
for line in source_lines:
    if "Convert the model from onnx to tflite format" in line:
        skip = True
        continue
    if skip and ".tflite" in line and line.strip().endswith("))"):
        skip = False
        continue
    if skip:
        continue
    filtered.append(line)

source = "".join(filtered)
namespace = {"__name__": "__main__", "__file__": TRAIN_PATH}
exec(compile(source, TRAIN_PATH, "exec"), namespace)
