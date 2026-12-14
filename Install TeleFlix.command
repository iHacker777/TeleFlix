#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"
chmod +x "${SCRIPT_DIR}/install.sh"
"${SCRIPT_DIR}/install.sh"

