#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${RUNIVERSE_CONTAINER:-runiverse_biocheck}"

if ! docker inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "ERROR: Container '$CONTAINER_NAME' does not exist."
    exit 1
fi

if [[ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME")" != "true" ]]; then
    echo "ERROR: Container '$CONTAINER_NAME' is not running."
    echo "Start it with: docker start $CONTAINER_NAME"
    exit 1
fi

docker exec "$CONTAINER_NAME" bash -lc '
set -euo pipefail

CHECK_DIR=/tmp/runiverse-check
export R_LIBS_USER="$CHECK_DIR/pkglib"

mkdir -p "$R_LIBS_USER" "$CHECK_DIR"

if ! Rscript -e "stopifnot(requireNamespace(\"buildtools\", quietly=TRUE))"; then
    echo "ERROR: buildtools is not installed in this image."
    exit 1
fi

echo "Downloading R-universe actions/v12 check helpers..."
curl -fsSL https://raw.githubusercontent.com/r-universe-org/actions/v12/getdeps.R \
    -o "$CHECK_DIR/getdeps.R"
curl -fsSL https://raw.githubusercontent.com/r-universe-org/actions/v12/check.Renviron \
    -o "$CHECK_DIR/check.Renviron"
curl -fsSL https://raw.githubusercontent.com/r-universe-org/actions/v12/results.R \
    -o "$CHECK_DIR/results.R"

echo "Environment setup completed."
'
