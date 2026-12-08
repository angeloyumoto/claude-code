#!/bin/bash
# Social Toolkit launcher for Mac and Linux. On a Mac you can double-click "Start-Mac.command" instead.
cd "$(dirname "$0")" || exit 1
echo ""
echo "  ==========================================="
echo "    Social Toolkit"
echo "  ==========================================="
echo ""

pause_then_exit() {
  echo ""
  read -r -p "  Press Enter to close this window..." _
  exit "$1"
}

if [ ! -x ".venv/bin/python" ]; then
  PY=""
  for candidate in python3.13 python3.12 python3.14 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && \
       "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
      PY="$candidate"
      break
    fi
  done
  if [ -z "$PY" ]; then
    echo "  Python 3.10 or newer is needed (3.12 recommended)."
    echo "  Install it from https://www.python.org/downloads/ and then run this again."
    if command -v open >/dev/null 2>&1; then open "https://www.python.org/downloads/"; fi
    pause_then_exit 1
  fi
  echo "  First-time setup: creating a private Python environment..."
  "$PY" -m venv .venv || { echo "  Could not create the environment."; pause_then_exit 1; }
fi

.venv/bin/python run.py "$@"
status=$?
if [ $status -ne 0 ]; then
  echo "  The app stopped with an error (see the messages above)."
  pause_then_exit $status
fi
exit 0
