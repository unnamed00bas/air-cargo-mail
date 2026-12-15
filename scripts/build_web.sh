#!/usr/bin/env bash
# Упаковывает пакет mailproc для браузера: web/mailproc.zip и примеры web/emails.json
set -euo pipefail
cd "$(dirname "$0")/.."
rm -f web/mailproc.zip
find mailproc -name __pycache__ -prune -o -name '*.py' -print | zip -q web/mailproc.zip -@
cp data/emails.json web/emails.json
echo "web/ готов: $(ls web)"
