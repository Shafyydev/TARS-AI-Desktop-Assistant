#!/usr/bin/env python3
import sys

sys.path.insert(0, "/opt/openwakeword")

import openwakeword.train as train_module

# The smoke test only requires the ONNX model. Skip the optional
# ONNX-to-TFLite conversion, which can abort on TensorFlow/protobuf mismatches.
train_module.convert_onnx_to_tflite = lambda *args, **kwargs: None

train_module.main()
