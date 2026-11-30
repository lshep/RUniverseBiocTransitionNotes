#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "Usage: $0 /path/to/package.tar.gz"
    exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PACKAGE_TARBALL="$1"

if [[ ! -f "$PACKAGE_TARBALL" ]]; then
    echo "ERROR: Package tarball not found: $PACKAGE_TARBALL"
    exit 2
fi

PACKAGE_TARBALL="$(realpath "$PACKAGE_TARBALL")"
TARBALL_NAME="$(basename "$PACKAGE_TARBALL")"

# This is the separate check-only container setup script already created.
"$SCRIPT_DIR/setup-check-container.sh" "$PACKAGE_TARBALL"

# Run dependency preparation, the build-stage install prerequisite,
# R CMD check, and R-universe result interpretation.
"$SCRIPT_DIR/run-check.sh" "$TARBALL_NAME"
