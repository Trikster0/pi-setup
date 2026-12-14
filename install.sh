#!/usr/bin/env bash
# Установка обвязки pi на голую машину (macOS/Linux) — без Docker.
set -euo pipefail

PI_VERSION="${PI_VERSION:-1.5.0}"
SRC="$(cd "$(dirname "$0")" && pwd)/config"
DST="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"

command -v node >/dev/null || { echo "нужен node 22+ (nvm/fnm/brew)"; exit 1; }
command -v rsync >/dev/null || { echo "нужен rsync"; exit 1; }

npm install -g --ignore-scripts --no-fund --no-audit \
  "@earendil-works/pi-coding-agent@${PI_VERSION}"

if [ -d "$DST" ]; then
  backup="$DST.bak.$(date +%Y%m%d%H%M%S)"
  echo "сохраняю текущую обвязку в $backup"
  cp -a "$DST" "$backup"
fi

mkdir -p "$DST"
# auth.json и trust.json остаются машинными: провайдеры и доверенные пути не переносятся.
rsync -a --exclude auth.json --exclude trust.json "$SRC/" "$DST/"

ln -sfn "$(npm root -g)/@earendil-works/pi-coding-agent/node_modules" \
  "$DST/extensions/dev-pipeline/node_modules"

pi update --extensions

echo "готово: $DST"
echo "дальше: cp .env.example .env, заполнить ключ, запустить pi"
