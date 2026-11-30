#!/usr/bin/env bash
set -euo pipefail

PACKAGE_DIR="${1:-.}"
CONTAINER_NAME="${RUNIVERSE_CONTAINER:-runiverse_biocheck}"
IMAGE="${RUNIVERSE_IMAGE:-ghcr.io/r-universe-org/build-source:latest}"

if [[ ! -f "$PACKAGE_DIR/DESCRIPTION" ]]; then
    echo "ERROR: No DESCRIPTION file found in $PACKAGE_DIR"
    echo "Usage: $0 [/path/to/package-checkout]"
    exit 2
fi

PACKAGE_DIR="$(cd "$PACKAGE_DIR" && pwd)"

# Never replace an existing container.
if docker container inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "ERROR: Container '$CONTAINER_NAME' already exists."
    echo "It will not be overwritten or modified."
    echo "Choose another name using RUNIVERSE_CONTAINER."
    exit 1
fi

# Pull the latest version of the requested image.
echo "Pulling $IMAGE..."
docker pull "$IMAGE"

# Create a persistent container with the package mounted.
docker run -d \
    --name "$CONTAINER_NAME" \
    -v "$PACKAGE_DIR:/work" \
    -w /work \
    --entrypoint bash \
    "$IMAGE" -lc 'sleep infinity'

echo
echo "Container started successfully."
echo "Container: $CONTAINER_NAME"
echo "Image:     $IMAGE"
echo "Package:   $PACKAGE_DIR"
echo "Mount:     /work"
echo
echo "Next step: run setup-environment.sh"
