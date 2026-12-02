#!/usr/bin/env bash
# Run in the container; install into the same interpreter as its Python kernel.
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
python -m pip install -e "$ROOT/client_sdk_v2[jupyter]"
FEATURES_URL=${FEATURES_SERVICE_URL:-http://features:8080}
FEATURES_URL=${FEATURES_URL%/}
FEATURES_HOST=$(python -c 'import sys; from urllib.parse import urlparse; print(urlparse(sys.argv[1]).hostname or "")' "$FEATURES_URL")
# Dependencies are already installed by requirements/dev.txt and the Jupyter extra.
# Obtain the private wheel from Features, never from the public package index.
python -m pip install --no-deps --index-url "$FEATURES_URL/sdk/simple" \
    --trusted-host "$FEATURES_HOST" 'cisei-features-sdk[notebook]>=0.1.1,<0.2.0'
python -c 'from cisei_features_sdk.notebook import FeaturesNotebook; from cisei_planning_sdk_v2.jupyter import CellLinkInspector; import ipywidgets; print("Networking and Features notebook tools are ready.")'
