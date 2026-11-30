#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${RUNIVERSE_CONTAINER:-runiverse_biocheck}"

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 <package_tarball>"
    echo "Example: $0 BiocStyle_2.43.1.tar.gz"
    exit 2
fi

TARBALL="$1"

if [[ "$TARBALL" == */* ]]; then
    echo "ERROR: Supply the tarball filename, not a path."
    exit 2
fi

if ! docker inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "ERROR: Container '$CONTAINER_NAME' does not exist."
    exit 1
fi

if [[ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME")" != "true" ]]; then
    echo "ERROR: Container '$CONTAINER_NAME' is not running."
    exit 1
fi

docker exec "$CONTAINER_NAME" bash -lc '
set -euo pipefail

TARBALL="$1"
CHECK_DIR=/tmp/runiverse-check
TARBALL_PATH="$CHECK_DIR/$TARBALL"

for helper in getdeps.R check.Renviron results.R; do
    if [[ ! -f "$CHECK_DIR/$helper" ]]; then
        echo "ERROR: Missing $CHECK_DIR/$helper"
        echo "Run setup-environment.sh first."
        exit 1
    fi
done

if [[ ! -f "$TARBALL_PATH" ]]; then
    echo "ERROR: Package tarball not found: $TARBALL_PATH"
    exit 1
fi

cd "$CHECK_DIR"
export R_LIBS_USER="$CHECK_DIR/pkglib"

echo "Preparing check-stage dependencies..."
: > github_output.txt

R_ENVIRON_USER="$CHECK_DIR/check.Renviron" \
GITHUB_OUTPUT="$CHECK_DIR/github_output.txt" \
Rscript "$CHECK_DIR/getdeps.R" "$TARBALL_PATH"

echo "Installing package..."
mkdir -p mylib

R CMD INSTALL --library=mylib "$TARBALL_PATH" > install.log 2>&1

echo "Running R CMD check..."
set +e

R_CHECK_ENVIRON="$CHECK_DIR/check.Renviron" \
R CMD check "$TARBALL_PATH" \
    --library=mylib \
    --install=check:install.log \
    --no-manual --no-vignettes
CHECK_RC=$?

echo "Interpreting check results..."
Rscript "$CHECK_DIR/results.R"
RESULTS_RC=$?

set -e

echo "R CMD check exit status: $CHECK_RC"
echo "R-universe results exit status: $RESULTS_RC"

if [[ $CHECK_RC -ne 0 ]]; then
    exit "$CHECK_RC"
fi

exit "$RESULTS_RC"
' _ "$TARBALL"
