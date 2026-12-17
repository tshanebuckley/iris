recap @VERSION@: the Cellpose add-on (offline installer)

Cellpose (Cellpose-SAM, with PyTorch) as a second way to find nuclei, next to StarDist. It is a separate download because PyTorch would make recap's bundle too large for one
GitHub release file. recap must be installed first (the same version, @VERSION@).

Easiest: unzip this file next to recap's bundle (both folders in the same place) before running
recap's installer: it installs Cellpose too. To add Cellpose to an installed recap:

Windows 10/11:      double-click "Install Cellpose.bat"
Mac and Linux:      ./install-cellpose.sh   (a different install folder: ./install-cellpose.sh FOLDER)

It adds about 3 GB to recap's folder (a "cellpose" folder inside it). Cellpose-SAM's weights
(about 1.1 GB) come with this download only if it was built with them (a cellpose-models folder
here, or a file named cpsam next to this folder); otherwise Cellpose downloads them the first time
it runs, once, into ~/.cellpose/models.

Then choose it in the app: Settings tab > 2. Segmentation > Model: cellpose (for the workspace, a
batch or one image). Cellpose uses a graphics card when PyTorch can use one: on a Mac its own (this
add-on); an NVIDIA card with the add-on for graphics cards (recap-<version>-<system>-cellpose-gpu,
Windows and Linux; recap Setup: "Cellpose on an NVIDIA graphics card"). Otherwise, and whenever the
card fails, it runs on the processor: minutes per image. `recap cellpose` says which. Check its
masks yourself (step 4, Masks) before relying on its numbers.
