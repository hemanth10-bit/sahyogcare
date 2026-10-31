#!/bin/sh
# Regenerate api/requirements.txt for Vercel from uv.lock (no dev deps).
# Vercel Python functions are size-capped and have no Tesseract, so OCR and PHI-scrubbing packages
# (and their spaCy tree) are left out; they run locally/in compose only (ADR-15).
set -e
cd "$(dirname "$0")/.."
skip=""
for p in presidio-analyzer spacy pytesseract thinc blis srsly cymem preshed murmurhash wasabi catalogue \
         spacy-legacy spacy-loggers weasel confection langcodes language-data marisa-trie; do
  skip="$skip --no-emit-package $p"
done
# shellcheck disable=SC2086
uv export --no-dev --no-hashes --no-emit-project $skip -o api/requirements.txt
