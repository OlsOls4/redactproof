# RedactProof miners — single Railway service: 3 miners + proxy.
# Build context is the REPO ROOT; set Railway Dockerfile path to
# deploy/railway/Dockerfile (railway.toml at repo root already does).
# No secrets in the image: testnet hotkeys are injected at runtime via
# platform secret env vars (see deploy/railway/README.md). No coldkey
# is ever deployed.
FROM python:3.12-slim
WORKDIR /app

# bittensor SDK: hotkey-signed requests (btauth/1) + commitment signing.
# spaCy + en_core_web_sm (MIT, ~13 MB wheel, not on PyPI): NER miner.
RUN pip install --no-cache-dir "bittensor==11.3.18" "spacy>=3.8,<3.9" \
 && pip install --no-cache-dir \
    https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl

COPY pyproject.toml README.md ./
COPY src ./src
COPY neurons ./neurons
COPY deploy/railway/proxy.py deploy/railway/start.sh ./deploy/railway/
RUN pip install --no-cache-dir --no-deps . && chmod +x deploy/railway/start.sh

ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    WALLET_PATH=/tmp/wallets
# Railway injects $PORT; proxy binds it. Miners stay on 127.0.0.1.
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python3 -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8080')+'/health', timeout=4)" || exit 1
CMD ["sh", "deploy/railway/start.sh"]
