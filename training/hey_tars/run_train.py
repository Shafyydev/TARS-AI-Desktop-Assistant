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

# Correct the negative-weight schedule: the ramp from 1 to max_negative_weight
# collapses the model to predicting negative for all inputs. Use constant weight
# 1 for all examples so positives and negatives contribute equally.
source = source.replace(
    "weights = np.linspace(1, max_negative_weight, int(steps)).tolist()",
    "weights = [1]",
)

# Add conservative L2 regularization (weight decay) to the Adam optimizer to
# reduce overfitting to triggering speech patterns.
source = source.replace(
    "self.optimizer = optim.Adam(self.model.parameters(), lr=0.0001)",
    "self.optimizer = optim.Adam(self.model.parameters(), lr=0.0001, weight_decay=1e-4)",
)

namespace = {"__name__": "__main__", "__file__": TRAIN_PATH}
exec(compile(source, TRAIN_PATH, "exec"), namespace)
