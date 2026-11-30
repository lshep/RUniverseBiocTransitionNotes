#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${RUNIVERSE_CONTAINER:-runiverse_check_only}"

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 <package_tarball>"
    echo "Example: $0 BiocStyle_2.43.0.tar.gz"
    exit 2
fi

TARBALL="$1"

if [[ "$TARBALL" == */* ]]; then
    echo "ERROR: Supply the tarball filename, not a path."
    exit 2
fi

if ! docker container inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    echo "ERROR: Container '$CONTAINER_NAME' does not exist."
    echo "Run setup-check-container.sh first."
    exit 1
fi

if [[ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME")" != "true" ]]; then
    echo "ERROR: Container '$CONTAINER_NAME' is not running."
    echo "Start it with: docker start $CONTAINER_NAME"
    exit 1
fi

if ! docker exec "$CONTAINER_NAME" test -f "/check-input/$TARBALL"; then
    echo "ERROR: /check-input/$TARBALL not found in the container."
    echo "Create the container with setup-check-container.sh and this tarball."
    exit 1
fi

echo "Running R-universe v12 check reproduction..."
echo "Container: $CONTAINER_NAME"
echo "Tarball:   $TARBALL"
echo "Results:   /tmp/runiverse-check (inside container)"
echo

if docker exec "$CONTAINER_NAME" bash -lc '
set -euo pipefail

TARBALL="$1"
CHECK_DIR=/tmp/runiverse-check
SOURCEPKG="/check-input/$TARBALL"

mkdir -p "$CHECK_DIR/pkglib" "$CHECK_DIR/mylib"
cd "$CHECK_DIR"

export R_LIBS_USER="$CHECK_DIR/pkglib"
export R_ENVIRON_USER="$CHECK_DIR/check.Renviron"
export GITHUB_OUTPUT="$CHECK_DIR/github_output.txt"

echo "Downloading official R-universe actions/v12 helpers..."
curl -fsSL https://raw.githubusercontent.com/r-universe-org/actions/v12/getdeps.R \
    -o "$CHECK_DIR/getdeps.R"
curl -fsSL https://raw.githubusercontent.com/r-universe-org/actions/v12/check.Renviron \
    -o "$CHECK_DIR/check.Renviron"
curl -fsSL https://raw.githubusercontent.com/r-universe-org/actions/v12/results.R \
    -o "$CHECK_DIR/results.R"

: > "$GITHUB_OUTPUT"

echo
echo "===== Preparing check-stage dependencies (getdeps.R) ====="
Rscript "$CHECK_DIR/getdeps.R" "$SOURCEPKG"

echo
echo "===== Reproducing the R-universe Linux build prerequisite ====="
echo "R CMD INSTALL $SOURCEPKG --library=mylib --build"

R CMD INSTALL "$SOURCEPKG" --library=mylib --build 2>&1 | tee "$CHECK_DIR/install.log"

echo
echo "===== Running the R-universe Linux check command ====="
echo "R CMD check $SOURCEPKG --library=mylib --install=check:install.log --no-manual --no-vignettes"

# The official v12 action allows R CMD check to return non-zero, then
# delegates interpretation and the final status to results.R.
R_CHECK_ENVIRON="$CHECK_DIR/check.Renviron" \
    R CMD check "$SOURCEPKG" \
        --library=mylib \
        --install=check:install.log \
        --no-manual --no-vignettes || true

echo
echo "===== Interpreting check results (results.R) ====="
Rscript "$CHECK_DIR/results.R"
' _ "$TARBALL"
then
    RUN_RC=0
else
    RUN_RC=$?
fi

echo
echo "Container execution exit status: $RUN_RC"
echo "Check files remain in: $CONTAINER_NAME:/tmp/runiverse-check"

exit "$RUN_RC"
