#!/bin/sh
# recap @VERSION@: offline installer for Linux and macOS.
#   ./install.sh [folder]     default: ~/Applications/recap-@VERSION@ (Mac), ~/.local/share/recap/@VERSION@ (Linux)
# Set RECAP_NO_ICON=1 to skip the desktop icon, RECAP_QUIET_INSTALL=1 for no notification at the end
# (recap Setup sets it: it says itself how the installation went).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"

# At the end, a notification says that recap is installed, or that it is not (also when this window
# is behind others). Not from recap Setup, in a test (CI), or where there is no desktop.
tell() {
  [ "${RECAP_QUIET_INSTALL:-0}" = "1" ] && return 0
  [ -n "${CI:-}" ] && return 0
  case "$(uname -s)" in
    Darwin) osascript -e "display notification \"$1\" with title \"recap @VERSION@\"" >/dev/null 2>&1 || true ;;
    *) command -v notify-send >/dev/null 2>&1 && notify-send "recap @VERSION@" "$1" >/dev/null 2>&1 || true ;;
  esac
}
finished=0
trap 'if [ "$finished" != "1" ]; then echo; echo "NOT INSTALLED: the installer stopped (see above)."; tell "recap was NOT installed: see the installer window."; fi' EXIT
case "$(uname -s)" in
  Darwin) DEFAULT="$HOME/Applications/recap-@VERSION@" ;;
  *) DEFAULT="${XDG_DATA_HOME:-$HOME/.local/share}/recap/@VERSION@" ;;
esac
TARGET="${1:-$DEFAULT}"
echo "Installing recap @VERSION@ into $TARGET (a few minutes)..."
# a recap already in that folder (an older version installed there) is replaced, not mixed with
if [ -f "$TARGET/recap" ] && [ -d "$TARGET/env" ]; then
  echo "Replacing the recap that is in $TARGET..."
  rm -rf "$TARGET"
fi
mkdir -p "$TARGET"
"$HERE/recap-env.sh" -o "$TARGET" -s bash -q

# the pretrained StarDist model, so the first run needs no internet (kept if already there:
# StarDist may have cached it differently, and copying over it fails)
if [ -e "$HOME/.keras/models/StarDist2D/2D_versatile_fluo" ]; then
  echo "StarDist model already in $HOME/.keras/models (kept)"
else
  mkdir -p "$HOME/.keras/models"
  cp -R "$HERE/stardist-models/StarDist2D" "$HOME/.keras/models/"
fi

cat > "$TARGET/recap" <<EOS
#!/bin/bash
# recap launcher: activates the installed environment and runs recap.
. "$TARGET/activate.sh"
export RECAP_LAUNCHER="$TARGET/recap"
exec python -m recap "\$@"
EOS
chmod +x "$TARGET/recap"
"$TARGET/recap" --version

# older versions next to this one are removed (RECAP_KEEP_OLDER=1 keeps them); workspaces are never touched
if [ "${RECAP_KEEP_OLDER:-0}" != "1" ]; then "$TARGET/recap" remove-older || true; fi
# the script AI apps (Claude, OpenCode...) start recap with now starts this version
"$TARGET/recap" stable-launcher >/dev/null || true
if [ "${RECAP_NO_ICON:-0}" != "1" ]; then "$TARGET/recap" desktop-icon; fi
echo
echo "Done. Open recap from its desktop icon, or run:  $TARGET/recap --help"
finished=1
tell "recap is installed in $TARGET. Open it from its desktop icon."
