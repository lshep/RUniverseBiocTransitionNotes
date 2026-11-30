#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${RUNIVERSE_CONTAINER:-runiverse_biocheck}"

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 <destination_directory>"
    echo "Example: $0 ./BiocStyle-build"
    exit 2
fi

DEST_DIR="$1"
BUILD_DIR="/tmp/runiverse-check"

if ! docker container inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "ERROR: Container '$CONTAINER_NAME' does not exist."
    exit 1
fi

if [[ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME")" != "true" ]]; then
    echo "ERROR: Container '$CONTAINER_NAME' is not running."
    exit 1
fi

if [[ -e "$DEST_DIR" ]]; then
    echo "ERROR: Destination already exists: $DEST_DIR"
    echo "Choose a new destination directory."
    exit 1
fi

TARBALLS="$(docker exec "$CONTAINER_NAME" bash -lc \
    'find /tmp/runiverse-check -maxdepth 1 -type f -name "*.tar.gz" -print')"

if [[ -z "$TARBALLS" ]]; then
    echo "ERROR: No built tarballs found in $BUILD_DIR."
    echo "Run build-package.sh first."
    exit 1
fi

mkdir -p "$DEST_DIR"

echo "Retrieving built tarball(s) from $CONTAINER_NAME..."

while IFS= read -r TARBALL; do
    [[ -z "$TARBALL" ]] && continue
    docker cp "$CONTAINER_NAME:$TARBALL" "$DEST_DIR/"
done <<< "$TARBALLS"

echo
echo "Tarball(s) retrieved to: $DEST_DIR"
