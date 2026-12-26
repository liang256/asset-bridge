#!/bin/sh
# Builds and installs the extension into a throwaway Blender profile, then runs
# blender_check.py against the mock backend. Your own Blender setup is untouched.
#   BLENDER=/path/to/blender tests/run_blender_check.sh
set -eu
cd "$(dirname "$0")/.."
BLENDER=${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}
PORT=${PORT:-8766}
work=$(mktemp -d)
server=
trap '[ -z "$server" ] || kill "$server"; rm -rf "$work"' EXIT
export BLENDER_USER_RESOURCES="$work/profile" MOCK_URL="http://127.0.0.1:$PORT"
mkdir "$BLENDER_USER_RESOURCES"

"$BLENDER" --command extension validate asset_bridge
"$BLENDER" --command extension build --source-dir asset_bridge --output-filepath "$work/asset_bridge.zip"
"$BLENDER" --command extension install-file -r user_default -e "$work/asset_bridge.zip"
.venv/bin/uvicorn mock_backend.app:app --port "$PORT" --log-level warning &
server=$!
curl -s -o /dev/null --retry 50 --retry-delay 1 --retry-connrefused --max-time 20 "$MOCK_URL/assets"
"$BLENDER" -b --online-mode --python-exit-code 1 --python tests/blender_check.py
