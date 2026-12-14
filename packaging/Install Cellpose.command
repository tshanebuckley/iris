#!/bin/sh
# Double-click (Mac) to add Cellpose to an installed recap.
cd "$(dirname "$0")" && ./install-cellpose.sh
echo; read -r -p "Press Return to close." _
