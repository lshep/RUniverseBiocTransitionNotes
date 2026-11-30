#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${RUNIVERSE_CONTAINER:-runiverse_check_only}"

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 <destination_directory>"
    echo "Example: $0 ./BiocStyle-check-results"
    exit 2
fi

DEST_DIR="$1"
CHECK_DIR="/tmp/runiverse-check"

if ! docker container inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "ERROR: Container '$CONTAINER_NAME' does not exist."
    exit 1
fi

if ! docker exec "$CONTAINER_NAME" test -d "$CHECK_DIR"; then
    echo "ERROR: $CHECK_DIR does not exist inside the container."
    echo "Run the check first."
    exit 1
fi

if [[ -e "$DEST_DIR" ]]; then
    echo "ERROR: Destination already exists: $DEST_DIR"
    echo "Choose a new destination directory."
    exit 1
fi

mkdir -p "$DEST_DIR"

echo "Retrieving check diagnostics from $CONTAINER_NAME..."

R_CHECK_DIR="$(docker exec "$CONTAINER_NAME" bash -lc \
    'find /tmp/runiverse-check -maxdepth 1 -type d -name "*.Rcheck" -print -quit')"

if [[ -n "$R_CHECK_DIR" ]]; then
    docker cp "$CONTAINER_NAME:$R_CHECK_DIR" "$DEST_DIR/"
fi

for FILE in \
    checkdetails.txt \
    checkresults.txt \
    install.log \
    github_output.txt \
    getdeps.R \
    results.R \
    check.Renviron
do
    if docker exec "$CONTAINER_NAME" test -f "$CHECK_DIR/$FILE"; then
        docker cp "$CONTAINER_NAME:$CHECK_DIR/$FILE" "$DEST_DIR/"
    fi
done

echo
echo "Results retrieved to: $DEST_DIR"
echo "Dependency libraries and generated binary tarball were not retrieved."
