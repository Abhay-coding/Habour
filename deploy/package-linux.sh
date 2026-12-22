#!/bin/sh
# Build the Linux release package and its checksum from committed files only.
set -eu
cd "$(dirname "$0")/.."
out=${1:-dist}
mkdir -p "$out"
git archive --format=tar --prefix=harbor/ HEAD harbor deploy scripts requirements.txt README.md | gzip -n > "$out/harbor-linux.tar.gz"
(cd "$out" && sha256sum harbor-linux.tar.gz > harbor-linux.tar.gz.sha256)
echo "$out/harbor-linux.tar.gz"
