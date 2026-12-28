#!/bin/sh
set -eu

project=$(CDPATH='' cd -- "$(dirname "$0")/.." && pwd)
source=$(CDPATH='' cd -- "$1" && pwd)
shift

GCC_IMAGE_STAMP=$(cat "$project/config/gcc-image")
export GCC_IMAGE_STAMP
exec "${DOCKER:-docker}" run --rm --user "$(id -u):$(id -g)" \
    -e GCC_IMAGE_STAMP -v "$source:/opt/code" -w /opt/code "$GCC_IMAGE_STAMP" "$@"
