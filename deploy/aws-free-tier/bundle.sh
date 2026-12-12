#!/bin/bash
# Packs the repository at its current commit for the test server: .build/syntegra.tar.gz.
# Only committed files go in (git archive), so local secrets, .venv and node_modules never do.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(git -C "$HERE" rev-parse --show-toplevel)
if [ -n "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]; then
  echo "note: uncommitted changes are not included; the bundle is commit $(git -C "$ROOT" rev-parse --short HEAD)" >&2
fi
mkdir -p "$HERE/.build"
git -C "$ROOT" archive --format=tar.gz -o "$HERE/.build/syntegra.tar.gz" HEAD
echo "bundle: $HERE/.build/syntegra.tar.gz (commit $(git -C "$ROOT" rev-parse --short HEAD))"
