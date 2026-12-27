# IRIS as a Nix package: an `iris` command, a desktop entry and the icon.
#
# IRIS's own packages (TensorFlow, StarDist, napari, Qt) are not built by Nix. They are the ones
# pixi.lock names, the same as on every other system, so the counts are the same: the first run of
# a version copies IRIS's source out of the Nix store, has pixi install the environment beside it
# (several GB, downloaded once) and builds the compiled steps (iris-fast) with it, all under
# ~/.local/share/iris-nix. Later runs start at once.
#
# The programs pixi installs expect a loader at /lib64/ld-linux-x86-64.so.2. A NixOS has one only
# with nix-ld; without it, `iris` runs itself inside an FHS environment (buildFHSEnv), which has
# one. `fhs = true` always does (the package iris-fhs); IRIS_NIX_FHS=1 or 0 decides it for one run.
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
  isLinux = stdenvNoCC.hostPlatform.isLinux;

  # Installs the environment once, then runs IRIS in it.
  runner = writeShellApplication {
    name = "iris-in-its-environment";
    runtimeInputs = [
      pixi
      coreutils
    ];
    text = ''
      src=${src}
      data="''${XDG_DATA_HOME:-$HOME/.local/share}/iris-nix"
      dir="$data/$(basename "$src")"
      python="$dir/.pixi/envs/default/bin/python"

      if [ ! -e "$dir/.ready" ]; then
        echo "IRIS: preparing its environment (the first run of this version: several GB are downloaded)..." >&2
        mkdir -p "$data"
        if [ ! -e "$dir/pixi.toml" ]; then
          # (the Nix store is read-only, and pixi keeps the environment beside the source)
          rm -rf "$dir.tmp"
          cp -R --no-preserve=mode,ownership "$src" "$dir.tmp"
          mv "$dir.tmp" "$dir"
        fi
        pixi install --manifest-path "$dir/pixi.toml" --locked >&2

        # The compiled steps (rust/iris-fast), built with the environment's own Python and a Rust
        # from the same place as the rest (conda-forge). IRIS gives the same results without them,
        # so a build that fails is said and passed over. IRIS_NIX_NO_FAST=1 skips it.
        if [ -z "''${IRIS_NIX_NO_FAST:-}" ]; then
          echo "IRIS: building its compiled steps (iris-fast)..." >&2
          rm -rf "$dir/fast" "$dir/fast-wheel"
          if pixi exec --spec "maturin>=1.7,<2" --spec rust --spec c-compiler \
            maturin build --release --manifest-path "$dir/rust/iris-fast/Cargo.toml" \
            -i "$python" --out "$dir/fast-wheel" >&2 \
            && "$python" -m zipfile -e "$dir"/fast-wheel/iris_fast-*.whl "$dir/fast" >&2; then
            rm -rf "$dir/fast-wheel" "$dir/rust/iris-fast/target"
          else
            rm -rf "$dir/fast" "$dir/fast-wheel"
            echo "IRIS: its compiled steps could not be built. IRIS works the same, slower on large images." >&2
          fi
        fi

        touch "$dir/.ready"
        # the environments of the versions this one replaces
        for old in "$data"/*-source; do
          if [ "$old" != "$dir" ]; then
            rm -rf "$old"
          fi
        done
      fi

      if [ -d "$dir/fast" ]; then
        export PYTHONPATH="$dir/fast''${PYTHONPATH:+:$PYTHONPATH}"
      fi
      # (-q: pixi repeats a note about pixi.toml on every start otherwise)
      exec pixi run -q --manifest-path "$dir/pixi.toml" --frozen iris "$@"
    '';
  };

  # The same, where /lib64 has a loader for the programs pixi installs (Linux).
  fhsEnv = buildFHSEnv {
    name = "iris-fhs-env";
    targetPkgs = _: [ runner ];
    runScript = "iris-in-its-environment";
  };

  # The command people run.
  launcher = writeShellApplication {
    name = "iris";
    runtimeInputs = [ coreutils ];
    text = ''
      # What IRIS starts itself again with, and tells AI apps to start: this command. Where a
      # profile holds this very version, the profile's path, which stays the same after an update.
      if [ -z "''${IRIS_LAUNCHER:-}" ]; then
        IRIS_LAUNCHER="$0"
        for p in "$HOME/.nix-profile/bin/iris" "/etc/profiles/per-user/''${USER:-}/bin/iris" /run/current-system/sw/bin/iris; do
          if [ -x "$p" ] && [ "$(readlink -f "$p")" = "$(readlink -f "$0")" ]; then
            IRIS_LAUNCHER="$p"
            break
          fi
        done
        export IRIS_LAUNCHER
      fi
    ''
    + lib.optionalString isLinux ''

      # A NixOS without nix-ld has no loader for the programs pixi installs: an FHS environment has.
      use_fhs="''${IRIS_NIX_FHS:-${if fhs then "1" else ""}}"
      if [ -z "$use_fhs" ] && [ -e /etc/NIXOS ] && [ -z "''${NIX_LD:-}" ]; then
        case "$(readlink -f /lib64/ld-linux-x86-64.so.2 2>/dev/null || true)" in
          *nix-ld*) ;;
          *) use_fhs=1 ;;
        esac
      fi
      if [ "$use_fhs" = 1 ]; then
        exec ${fhsEnv}/bin/iris-fhs-env "$@"
      fi
    ''
    + ''

      exec ${runner}/bin/iris-in-its-environment "$@"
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
in
symlinkJoin {
  name = "iris-${version}";
  paths = [
    launcher
    share
  ];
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
}
