FROM python:3.10-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        wget \
        curl \
        ca-certificates \
        ffmpeg \
        sox \
        libsndfile1 \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt

# Piper sample generator (Linux-only, required by openWakeWord training)
RUN git clone --branch v2.0.0 --depth 1 https://github.com/rhasspy/piper-sample-generator.git /opt/piper-sample-generator
RUN mkdir -p /opt/piper-sample-generator/models
RUN wget -q -O /opt/piper-sample-generator/models/en_US-libritts_r-medium.pt \
    https://github.com/rhasspy/piper-sample-generator/releases/download/v2.0.0/en_US-libritts_r-medium.pt

# openWakeWord training implementation
RUN git clone --depth 1 https://github.com/dscripka/openwakeword.git /opt/openwakeword
RUN mkdir -p /opt/openwakeword/openwakeword/resources/models
RUN wget -q -O /opt/openwakeword/openwakeword/resources/models/embedding_model.onnx \
    https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/embedding_model.onnx
RUN wget -q -O /opt/openwakeword/openwakeword/resources/models/embedding_model.tflite \
    https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/embedding_model.tflite
RUN wget -q -O /opt/openwakeword/openwakeword/resources/models/melspectrogram.onnx \
    https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/melspectrogram.onnx
RUN wget -q -O /opt/openwakeword/openwakeword/resources/models/melspectrogram.tflite \
    https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/melspectrogram.tflite

COPY training/hey_tars/requirements.txt /tmp/requirements.hey-tars.txt
RUN pip install --upgrade "pip" "setuptools==75.8.0" "wheel"
RUN pip install -r /tmp/requirements.hey-tars.txt
RUN pip install -e /opt/openwakeword
RUN if [ -f /opt/piper-sample-generator/requirements.txt ]; then pip install -r /opt/piper-sample-generator/requirements.txt; fi

WORKDIR /workspace/tars
COPY . /workspace/tars

RUN mkdir -p /workspace/tars/training/hey_tars/background \
            /workspace/tars/training/hey_tars/rir \
            /workspace/tars/training/hey_tars/output

CMD ["python", "training/hey_tars/run_smoke.py"]
