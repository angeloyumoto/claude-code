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
# The environment from before such a switch, kept until the new one is made (see put_back)
old=""

# Right after a switch, when the new environment couldn't be made: the one from before still works, so it is put
# back and the app starts as before. Fails when there is none to put back.
put_back() {
  [ -n "$old" ] || return 1
  rm -rf .venv 2>/dev/null
  # One that couldn't be deleted stays: mv would put the old one inside it
  if [ -e .venv ] || [ -L .venv ] || ! mv "$old" .venv 2>/dev/null; then
    return 1
  fi
  old=""
  echo "  Couldn't switch the app over now. It starts as before, with the Python it used until now."
  echo ""
}

while :; do
  # Judge the environment by whether it runs: if the Python that made it was removed, the file is still there.
  # One made by a too-old Python is rebuilt too, with a newer one if there is one.
  if ! .venv/bin/python -c 'import pip, sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
    PY=""
    # First a Python that can also make the environment: on Debian and Ubuntu that takes a package of its own
    # (python3.X-venv), and run.py's check (start_file_python) asks the same. Then any, so that the message below
    # can name the package that's missing.
    for check in "import sys, venv, ensurepip" "import sys"; do
      # Last, the Python that run.py was opened with, when run.py handed over to this file
      for candidate in python3.13 python3.12 python3.14 python3.11 python3 "${SOCIAL_TOOLKIT_PYTHON:-}"; do
        if command -v "$candidate" >/dev/null 2>&1 && \
           "$candidate" -c "$check; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >/dev/null 2>&1; then
          PY="$candidate"
          break 2
        fi
      done
    done
    if [ -z "$PY" ]; then
      put_back && continue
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
    if [ -n "$old" ] || [ -e .venv ]; then  # after a switch, or the one there doesn't run any more
      echo "  Setting up again: creating a new private Python environment..."
    else
      echo "  First-time setup: creating a private Python environment..."
    fi
    "$PY" -c 'import sys; print("  Using Python", sys.version.split()[0])'
    # --clear: a broken .venv left in place keeps its dead links
    "$PY" -m venv --clear .venv || {
      echo "  Could not create the environment."
      if [ "$(uname)" = "Linux" ]; then
        echo "  You may need to install the venv package for $PY first (for example: sudo apt install $PY-venv)."
      fi
      put_back && continue
      pause_then_exit 1
    }
  fi
  if [ -n "$old" ]; then  # the new environment is made, so the one from before can go
    rm -rf "$old" 2>/dev/null
    old=""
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
  # the app then starts as before, and the next start asks again. Old copies left from earlier switches are
  # deleted first, quietly. One that can't be deleted (a file in it that belongs to another user, say) only keeps
  # its name, and this copy takes the next free one: mv would put the .venv inside a folder that's there.
  rm -rf .venv-old* 2>/dev/null
  old=.venv-old
  n=1
  while [ -e "$old" ] || [ -L "$old" ]; do
    n=$((n + 1))
    old=".venv-old-$n"
  done
  if ! mv .venv "$old" 2>/dev/null; then
    old=""
    echo "  Couldn't switch the app over now: the \".venv\" folder next to this file couldn't be moved."
    echo "  It starts as before. To switch, close every Social Toolkit window, then start the app again."
    echo ""
  fi
done
if [ $status -ne 0 ]; then
  echo "  The app stopped with an error (see the messages above)."
  echo "  If this keeps happening, delete the \".venv\" folder next to this file and try again."
  pause_then_exit $status
fi
exit 0
