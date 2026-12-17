#!/usr/bin/env bash
# CI helper: verified official release for Linux x86_64; never installs globally.
set -euo pipefail
[[ $(uname -s) = Linux && $(uname -m) = x86_64 && $# -eq 1 ]]
dest=$1
mkdir -p "$dest"
[[ ! -e "$dest/oasdiff" && ! -L "$dest/oasdiff" ]]
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
asset=oasdiff_1.45.0_linux_amd64.tar.gz
curl --proto '=https' --fail --silent --show-error --location \
  "https://github.com/oasdiff/oasdiff/releases/download/v1.45.0/$asset" -o "$tmp/$asset"
printf '%s  %s\n' faf630348c2618d855cefa27ecb3b35dd72e3cc4b8d938b9bc3a6cc2689c7d38 "$tmp/$asset" | sha256sum --check --strict
tar -xzf "$tmp/$asset" -C "$tmp" oasdiff
install -m 755 "$tmp/oasdiff" "$dest/oasdiff"
