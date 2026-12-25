#!/bin/sh
# Build the Linux release package and its checksum from committed files only.
set -eu
cd "$(dirname "$0")/.."
out=${1:-dist}
mkdir -p "$out"
work=$(mktemp -d "$out/.harbor-linux.XXXXXX")
trap 'rm -f "$work/source.tar" "$work/harbor-linux.tar.gz" "$work/harbor-linux.tar.gz.sha256"; rmdir "$work"' EXIT
git archive --format=tar --prefix=harbor/ -o "$work/source.tar" HEAD harbor deploy scripts requirements.txt README.md
name=harbor-linux.tar.gz
gzip -n < "$work/source.tar" > "$work/$name"
tar -tzf "$work/$name" harbor/deploy/install.sh harbor/harbor/server.py harbor/harbor/static/index.html > /dev/null
(cd "$work" && sha256sum "$name" > "$name.sha256" && sha256sum -c "$name.sha256")
mv "$work/$name" "$work/$name.sha256" "$out/"
echo "$out/harbor-linux.tar.gz"
