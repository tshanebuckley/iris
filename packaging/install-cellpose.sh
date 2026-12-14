#!/bin/sh
# recap @VERSION@: the Cellpose add-on for Linux and macOS (PyTorch and Cellpose-SAM, CPU).
#   ./install-cellpose.sh [recap folder]   default: where recap's installer puts recap @VERSION@
# recap's own installer runs this when this folder is next to it.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
case "$(uname -s)" in
  Darwin) DEFAULT="$HOME/Applications/recap-@VERSION@" ;;
  *) DEFAULT="${XDG_DATA_HOME:-$HOME/.local/share}/recap/@VERSION@" ;;
esac
TARGET="${1:-$DEFAULT}"
if [ ! -x "$TARGET/recap" ]; then
  echo "recap @VERSION@ is not installed in $TARGET: install recap first (install.sh)" >&2
  exit 1
fi
echo "Installing Cellpose into $TARGET/cellpose (a few minutes)..."
rm -rf "$TARGET/cellpose"
mkdir -p "$TARGET/cellpose"
"$HERE/recap-cellpose-env.sh" -o "$TARGET/cellpose" -s bash -q

# Cellpose-SAM's weights, if this folder carries them (else Cellpose downloads them on first use)
for f in "$HERE/cellpose-models/cpsam" "$HERE/cpsam" "$(dirname "$HERE")/cpsam"; do
  if [ -f "$f" ]; then
    mkdir -p "$HOME/.cellpose/models"
    if [ -e "$HOME/.cellpose/models/cpsam" ]; then echo "Cellpose-SAM weights already in ~/.cellpose/models (kept)"
    else echo "Copying Cellpose-SAM's weights (about 1.1 GB)..."; cp "$f" "$HOME/.cellpose/models/"; fi
    break
  fi
done
echo "Checking that Cellpose runs here..."
"$TARGET/recap" cellpose
echo "Cellpose is installed: choose it in the app (Settings > 2. Segmentation > Model)."
