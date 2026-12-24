IRIS @VERSION@ (Image Reasoning and Interpretation System): offline installer

IRIS is under development: check its masks and counts yourself (step 3, Masks) before relying on them and
keep copies of your images. It is provided "as is", without warranty (MIT license, LICENSE).

Everything IRIS needs is in this folder (Python, StarDist/TensorFlow, napari, the StarDist
model). No internet is needed to install or to run.

Windows 10/11:      double-click "Install IRIS.exe" (publisher: @PUBLISHER@)
Mac (Apple silicon, macOS 13.3 or later): double-click "Install IRIS.command" (if macOS blocks it:
                    right-click > Open)
Linux:              ./install.sh

Windows may warn that it cannot verify the publisher, because the installer is not signed with
a code-signing certificate yet: click "More info", then "Run anyway" (or "Run" in the "Open File -
Security Warning" box). Its Properties > Details show the publisher, @PUBLISHER@.

The installer unpacks IRIS into your user folder (no administrator rights needed) and puts an
IRIS icon on the desktop. Installing takes a few minutes; IRIS uses about 7 GB once installed
and needs about 12 GB free while installing. At the end a message says that IRIS is installed, or
that it is not and why. Older versions of IRIS next to it are removed (your workspaces never are).

AI apps: IRIS has no chat of its own (5.17). To ask Claude about a workspace, in IRIS choose Menu >
AI setup... > Save IRIS's plugin for Claude, and upload that file in Claude (Customize > Plugins >
Add plugin > Upload plugin). Updating IRIS later does not need a new plugin.

Documentation: docs/guide/ in the IRIS repository (start with docs/guide/README.md).

Uninstalling: on Windows, Settings > Apps > IRIS > Uninstall; on any
system, in a terminal, the launcher with "uninstall". It removes the
program, its icons and its Apps entry; your workspaces (images, counts, masks) are not touched.
