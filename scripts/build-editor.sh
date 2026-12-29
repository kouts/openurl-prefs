#!/bin/sh
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
upstream=${1:-}
revision=21eefc6424b59013e6da8a7a09410e19bbafb9f9
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT

if [ -z "$upstream" ]; then
    upstream="$stage/upstream"
    git init -q "$upstream"
    git -C "$upstream" fetch --depth=1 --no-tags https://github.com/jens-maus/libopenurl.git "$revision"
fi

git -C "$upstream" archive --output="$stage/upstream.tar" "$revision" raPrefs include locale
tar -xf "$stage/upstream.tar" -C "$stage"
(
    cd "$stage"
    git apply "$root/patches/editor.patch"
)
sh "$root/scripts/run-toolchain.sh" "$stage" make -C raPrefs OS=os3 DEBUG= OBJDIR=../build/obj/openurl-os3 BINDIR=../build
install -D -m 755 "$stage/build/OpenURL" "$root/build/OpenURL"
