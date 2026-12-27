# IRIS as a Nix package: an `iris` command, a desktop entry and the icon.
#
# IRIS's own packages (TensorFlow, StarDist, napari, Qt) are not built by Nix. They are the ones
# pixi.lock names, the same as on every other system, so the counts are the same: the first run of
# a version copies IRIS's source out of the Nix store and has pixi install the environment beside
# it (several GB, downloaded once), under ~/.local/share/iris-nix. Later runs start at once.
#
# `fhs = true` wraps it in an FHS environment (buildFHSEnv, Linux): for a NixOS without nix-ld,
# where the programs pixi installs cannot find their loader (/lib64/ld-linux-x86-64.so.2).
{
  lib,
  stdenvNoCC,
  writeShellApplication,
  buildFHSEnv,
  makeDesktopItem,
  symlinkJoin,
  coreutils,
  pixi,
  src, # IRIS's source (the flake itself)
  version,
  fhs ? false,
}:
let
  launcher = writeShellApplication {
    name = "iris";
    runtimeInputs = [
      pixi
      coreutils
    ];
    text = ''
      src=${src}
      data="''${XDG_DATA_HOME:-$HOME/.local/share}/iris-nix"
      dir="$data/$(basename "$src")"

      if [ ! -e "$dir/.ready" ]; then
        echo "IRIS: preparing its environment (the first run of this version: several GB are downloaded)..." >&2
        if [ -e /etc/NIXOS ] && [ -z "''${NIX_LD:-}" ] && [ -z "''${IRIS_FHS:-}" ]; then
          echo "IRIS: this NixOS has no nix-ld, which the programs pixi installs need. Either set" >&2
          echo "      programs.nix-ld.enable = true; in your configuration, or use the package iris-fhs" >&2
          echo "      (nix run github:tshanebuckley/iris#iris-fhs)." >&2
        fi
        mkdir -p "$data"
        if [ ! -e "$dir/pixi.toml" ]; then
          # (the Nix store is read-only, and pixi keeps the environment beside the source)
          rm -rf "$dir.tmp"
          cp -R --no-preserve=mode,ownership "$src" "$dir.tmp"
          mv "$dir.tmp" "$dir"
        fi
        pixi install --manifest-path "$dir/pixi.toml" --locked >&2
        touch "$dir/.ready"
        # the environments of the versions this one replaces
        for old in "$data"/*-source; do
          if [ "$old" != "$dir" ]; then
            rm -rf "$old"
          fi
        done
      fi

      # What IRIS starts itself again with, and tells AI apps to start: this command. Where a
      # profile holds this very version, the profile's path, which stays the same after an update.
      if [ -z "''${IRIS_LAUNCHER:-}" ]; then
        IRIS_LAUNCHER="$0"
        for p in "$HOME/.nix-profile/bin/iris" "/etc/profiles/per-user/''${USER:-}/bin/iris" /run/current-system/sw/bin/iris; do
          if [ -x "$p" ] && { [ -n "''${IRIS_FHS:-}" ] || [ "$(readlink -f "$p")" = "$(readlink -f "$0")" ]; }; then
            IRIS_LAUNCHER="$p"
            break
          fi
        done
        export IRIS_LAUNCHER
      fi

      exec pixi run --manifest-path "$dir/pixi.toml" --frozen iris "$@"
    '';
  };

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

  meta = {
    description = "IRIS (Image Reasoning and Interpretation System): nuclear segmentation and HSV-1 infection scoring";
    homepage = "https://github.com/tshanebuckley/iris";
    license = lib.licenses.mit;
    mainProgram = "iris";
    platforms = [
      "x86_64-linux"
      "aarch64-darwin"
    ];
  };
in
if fhs then
  buildFHSEnv {
    name = "iris"; # (also what its command is called)
    inherit meta;
    targetPkgs = _: [ launcher ];
    profile = "export IRIS_FHS=1";
    runScript = "iris";
    extraInstallCommands = ''
      mkdir -p $out/share
      ln -s ${share}/share/icons ${share}/share/applications $out/share/
    '';
  }
else
  symlinkJoin {
    name = "iris-${version}";
    inherit meta;
    paths = [
      launcher
      share
    ];
  }
