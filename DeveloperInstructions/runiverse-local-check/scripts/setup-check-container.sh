#!/usr/bin/env bash
set -euo pipefail

PACKAGE_TARBALL="${1:-}"
CONTAINER_NAME="${RUNIVERSE_CONTAINER:-runiverse_check_only}"
IMAGE="${RUNIVERSE_CHECK_IMAGE:-ghcr.io/r-universe-org/base-image:latest}"

if [[ -z "$PACKAGE_TARBALL" || ! -f "$PACKAGE_TARBALL" ]]; then
    echo "ERROR: Supply an existing package tarball."
    echo "Usage: $0 /path/to/package.tar.gz"
    exit 2
fi

PACKAGE_TARBALL="$(realpath "$PACKAGE_TARBALL")"
PACKAGE_DIR="$(dirname "$PACKAGE_TARBALL")"

if docker container inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "ERROR: Container '$CONTAINER_NAME' already exists."
    echo "It will not be overwritten or modified."
    exit 1
fi

echo "Pulling $IMAGE..."
docker pull "$IMAGE"

echo "Creating independent R-universe check container..."

docker run -d \
    --name "$CONTAINER_NAME" \
    -v "$PACKAGE_DIR:/check-input:ro" \
    --entrypoint bash \
    "$IMAGE" -lc 'sleep infinity'

echo
echo "Check container created."
echo "Container: $CONTAINER_NAME"
echo "Image:     $IMAGE"
echo "Tarball:   $(basename "$PACKAGE_TARBALL")"
echo "Input:     /check-input"
