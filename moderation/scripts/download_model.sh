#!/usr/bin/env bash
# Downloads a NudeNet model into models/.
#   ./scripts/download_model.sh            -> models/640m.onnx
#   MODEL_URL=s3://my-bucket/640m.onnx ./scripts/download_model.sh   (host your own copy - safer long term)
set -euo pipefail

cd "$(dirname "$0")/.."
MODEL_NAME="${MODEL_NAME:-640m.onnx}"
MODEL_URL="${MODEL_URL:-https://github.com/notAI-tech/NudeNet/releases/download/v3.4-weights/${MODEL_NAME}}"
OUT="models/${MODEL_NAME}"

if [[ -f "$OUT" ]]; then
  echo "$OUT already exists, skipping"
  exit 0
fi

mkdir -p models
echo "Downloading $MODEL_URL -> $OUT"
if [[ "$MODEL_URL" == s3://* ]]; then
  aws s3 cp "$MODEL_URL" "$OUT"
else
  curl -fL --retry 3 -o "$OUT.tmp" "$MODEL_URL"
  mv "$OUT.tmp" "$OUT"
fi
ls -lh "$OUT"
