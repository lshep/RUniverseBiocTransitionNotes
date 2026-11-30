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

if [[ ! -f /work/DESCRIPTION ]]; then
    echo "ERROR: No DESCRIPTION file found in /work."
    exit 1
fi

echo "Preparing an isolated package source copy..."
rm -rf "$CHECK_DIR/source"
mkdir -p "$CHECK_DIR/source"
cp -a /work/. "$CHECK_DIR/source/"

DESC_HASH=$(sha256sum /work/DESCRIPTION | cut -d " " -f 1)
CACHE_FILE="$CHECK_DIR/dependencies.sha256"

echo "Installing package system dependencies..."
Rscript -e '\''buildtools::install_sysdeps("/tmp/runiverse-check/source")'\''

if [[ ! -f "$CACHE_FILE" ]] || [[ "$(cat "$CACHE_FILE")" != "$DESC_HASH" ]]; then
    echo "DESCRIPTION changed or dependencies not yet cached."
    echo "Installing package R dependencies..."
    Rscript -e '\''buildtools::install_dependencies("/tmp/runiverse-check/source")'\''

    echo "Checking for archived dependencies..."
    Rscript -e '\''buildtools::check_for_archived_deps("/tmp/runiverse-check/source")'\''

    printf "%s\n" "$DESC_HASH" > "$CACHE_FILE"
else
    echo "DESCRIPTION unchanged; skipping R dependency installation."
    echo "Skipping archived-dependency check."
fi

printf "%s\n" "buildtools::replace_rmarkdown_engine()" \
    > /tmp/vignettehack.R

cd "$CHECK_DIR"

echo "Building package..."

R_TEXI2DVICMD=emulation \
PDFLATEX=pdftinytex \
R_TESTS=/tmp/vignettehack.R \
R CMD build "$CHECK_DIR/source" --no-manual

echo
echo "Build completed. Tarball location:"
ls -lh "$CHECK_DIR"/*.tar.gz
'
