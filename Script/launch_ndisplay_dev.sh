#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CFG_REL_PATH="Config/nDisplay/SIRV_3TVs_DevPreview.ndisplay"
LOG_NAME="nDisplay_DevPreview.log"

# shellcheck source=_launch_ndisplay_common.sh
source "${SCRIPT_DIR}/_launch_ndisplay_common.sh"
launch_sirv_ndisplay "$@"
