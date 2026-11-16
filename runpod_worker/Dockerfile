# Runpod Serverless Container: Molmo2-8B + SAM 2 Spatial Grounding
FROM nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.11 \
    python3.11-venv \
    python3-pip \
    git \
    wget \
    ffmpeg \
    libsm6 \
    libxext6 \
    && rm -rf /var/lib/apt/lists/*

RUN ln -sf /usr/bin/python3.11 /usr/bin/python && ln -sf /usr/bin/python3.11 /usr/bin/python3

WORKDIR /workspace

# Install PyTorch with CUDA 12.4
RUN python -m pip install --no-cache-dir --upgrade pip setuptools wheel
RUN python -m pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cu124

# Install requirements
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

# Download SAM 2 checkpoint
RUN mkdir -p /workspace/checkpoints && \
    wget -q https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_small.pt -O /workspace/checkpoints/sam2.1_hiera_small.pt

# Copy worker application
COPY handler.py /workspace/handler.py

CMD ["python", "-u", "/workspace/handler.py"]
