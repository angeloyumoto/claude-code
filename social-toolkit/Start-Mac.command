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

if [ ! -f "run.py" ]; then
  echo "  Unzip the whole social-toolkit folder first, then run this file from inside it."
  pause_then_exit 1
fi

# Tells run.py that this file can make its environment again, with a Python the free AI transcriber works with:
# run.py asks by ending with exit code 75. Only for the first run, so only once.
can_rebuild=1
while :; do
  # Judge the environment by whether it runs: if the Python that made it was removed, the file is still there.
  # One made by a too-old Python is rebuilt too, with a newer one if there is one.
  if ! .venv/bin/python -c 'import pip, sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
    PY=""
    # Last, the Python that run.py was opened with, when run.py handed over to this file
    for candidate in python3.13 python3.12 python3.14 python3.11 python3 "${SOCIAL_TOOLKIT_PYTHON:-}"; do
      if command -v "$candidate" >/dev/null 2>&1 && \
         "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
        PY="$candidate"
        break
      fi
    done
    if [ -z "$PY" ]; then
      echo "  Python 3.11 or newer is needed (3.14 or 3.13 recommended)."
      echo "  Install it from https://www.python.org/downloads/ and then run this again."
      # Only on a Mac: on some Linux systems "open" is a different program that prints a console error
      if [ "$(uname)" = "Darwin" ]; then
        open "https://www.python.org/downloads/"
      else
        echo "  On Linux you can also install it with your system's package manager."
      fi
      pause_then_exit 1
    fi
    echo "  First-time setup: creating a private Python environment..."
    "$PY" -c 'import sys; print("  Using Python", sys.version.split()[0])'
    # --clear: a broken .venv left in place keeps its dead links
    "$PY" -m venv --clear .venv || {
      echo "  Could not create the environment."
      if [ "$(uname)" = "Linux" ]; then
        echo "  You may need to install the venv package for $PY first (for example: sudo apt install $PY-venv)."
      fi
      pause_then_exit 1
    }
  fi

  SOCIAL_TOOLKIT_CAN_REBUILD=$can_rebuild .venv/bin/python run.py "$@"
  status=$?
  # 75: run.py found a Python the free AI transcriber works with (it says so above). Delete the app's own
  # environment, the folder next to this file, and make it again with that Python. Another 75 is an error.
  if [ $status -ne 75 ] || [ -z "$can_rebuild" ]; then
    break
  fi
  can_rebuild=""
  # Moved aside first, which works all at once or not at all, so a .venv that can't go is never left half deleted:
  # the app then starts as before, and the next start asks again. A .venv-old left from before goes first: mv
  # would put the .venv inside it.
  rm -rf .venv-old
  if [ -e .venv-old ] || ! mv .venv .venv-old 2>/dev/null; then
    echo "  Couldn't switch the app over now: the \".venv\" folder next to this file couldn't be moved."
    echo "  It starts as before. To switch, close every Social Toolkit window, then start the app again."
    echo ""
    continue
  fi
  rm -rf .venv-old
done
if [ $status -ne 0 ]; then
  echo "  The app stopped with an error (see the messages above)."
  echo "  If this keeps happening, delete the \".venv\" folder next to this file and try again."
  pause_then_exit $status
fi
exit 0
