#!/bin/sh
# IRIS @VERSION@: offline installer for Linux and macOS.
#   ./install.sh [folder]     default: ~/Applications/iris-@VERSION@ (Mac), ~/.local/share/iris/@VERSION@ (Linux)
# Set IRIS_NO_ICON=1 to skip the desktop icon, IRIS_QUIET_INSTALL=1 for no notification at the end
# (IRIS Setup sets it: it says itself how the installation went).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"

# At the end, a notification says that IRIS is installed, or that it is not (also when this window
# is behind others). Not from IRIS Setup, in a test (CI), or where there is no desktop.
tell() {
  [ "${IRIS_QUIET_INSTALL:-0}" = "1" ] && return 0
  [ -n "${CI:-}" ] && return 0
  case "$(uname -s)" in
    Darwin) osascript -e "display notification \"$1\" with title \"IRIS @VERSION@\"" >/dev/null 2>&1 || true ;;
    *) command -v notify-send >/dev/null 2>&1 && notify-send "IRIS @VERSION@" "$1" >/dev/null 2>&1 || true ;;
  esac
}
finished=0
trap 'if [ "$finished" != "1" ]; then echo; echo "NOT INSTALLED: the installer stopped (see above)."; tell "IRIS was NOT installed: see the installer window."; fi' EXIT
case "$(uname -s)" in
  Darwin) DEFAULT="$HOME/Applications/iris-@VERSION@" ;;
  *) DEFAULT="${XDG_DATA_HOME:-$HOME/.local/share}/iris/@VERSION@" ;;
esac
TARGET="${1:-$DEFAULT}"
echo "Installing IRIS @VERSION@ into $TARGET (a few minutes)..."
# an IRIS already in that folder (an older version installed there) is replaced, not mixed with
if [ -f "$TARGET/iris" ] && [ -d "$TARGET/env" ]; then
  echo "Replacing the IRIS that is in $TARGET..."
  rm -rf "$TARGET"
fi
mkdir -p "$TARGET"
"$HERE/iris-env.sh" -o "$TARGET" -s bash -q

# the pretrained StarDist model, so the first run needs no internet (kept if already there:
# StarDist may have cached it differently, and copying over it fails)
if [ -e "$HOME/.keras/models/StarDist2D/2D_versatile_fluo" ]; then
  echo "StarDist model already in $HOME/.keras/models (kept)"
else
  mkdir -p "$HOME/.keras/models"
  cp -R "$HERE/stardist-models/StarDist2D" "$HOME/.keras/models/"
fi

cat > "$TARGET/iris" <<EOS
#!/bin/bash
# IRIS launcher: activates the installed environment and runs IRIS.
. "$TARGET/activate.sh"
export IRIS_LAUNCHER="$TARGET/iris"
exec python -P -m iris "\$@"
EOS
chmod +x "$TARGET/iris"
"$TARGET/iris" --version

# older versions next to this one are removed (IRIS_KEEP_OLDER=1 keeps them); workspaces are never touched
if [ "${IRIS_KEEP_OLDER:-0}" != "1" ]; then "$TARGET/iris" remove-older || true; fi
# the script AI apps (Claude, OpenCode...) start IRIS with now starts this version
"$TARGET/iris" stable-launcher >/dev/null || true
if [ "${IRIS_NO_ICON:-0}" != "1" ]; then "$TARGET/iris" desktop-icon; fi
echo
echo "Done. Open IRIS from its desktop icon, or run:  $TARGET/iris --help"
finished=1
tell "IRIS is installed in $TARGET. Open it from its desktop icon."
