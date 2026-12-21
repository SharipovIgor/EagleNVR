#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -m venv .ai-venv
.ai-venv/bin/python3 -m pip install --disable-pip-version-check -r requirements-ai.txt
.ai-venv/bin/python3 -m eagle.recognition provision
.ai-venv/bin/python3 -c "from eagle.ai import Detector; Detector('cpu');print('Eagle AI NVR · CPU model ready')"
