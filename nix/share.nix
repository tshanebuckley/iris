# The desktop entry and the icon of IRIS's Nix packages (nix/bundle.nix, nix/iris.nix).
{
  stdenvNoCC,
  makeDesktopItem,
  src, # IRIS's source (the flake itself)
  version,
}:
let
  desktopItem = makeDesktopItem {
    name = "IRIS"; # (the app calls itself IRIS to the desktop: the names must match for its window's icon)
    desktopName = "IRIS";
    genericName = "Image Reasoning and Interpretation System";
    comment = "Nuclear segmentation, counting and HSV-1 infection scoring";
    exec = "iris gui";
    icon = "iris";
    categories = [
      "Science"
      "Biology"
      "Graphics"
    ];
    startupWMClass = "IRIS";
  };

  share = stdenvNoCC.mkDerivation {
    pname = "iris-share";
    inherit version;
    dontUnpack = true;
    installPhase = ''
      install -Dm644 ${src}/src/iris/assets/iris.png $out/share/icons/hicolor/256x256/apps/iris.png
      mkdir -p $out/share/applications
      ln -s ${desktopItem}/share/applications/* $out/share/applications/
    '';
  };
in
share
