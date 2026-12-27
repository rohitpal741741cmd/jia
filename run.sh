#!/usr/bin/env bash
set -euo pipefail
export ASSISTANT_FILE_STT_CMD="${ASSISTANT_FILE_STT_CMD:-$HOME/.local/bin/stt_file_wrap.sh}"
exec python3 "$(dirname "$0")/assistant.py" "$@"
