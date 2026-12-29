# IRIS as a Nix package: an `iris` command, a desktop entry and the icon, with nothing to install
# on the first run and no pixi.
#
# It is a release's offline bundle (the file a lab PC installs from, nix/bundles.json names it and
# its hash), unpacked into the Nix store when the package is built: the same Python, TensorFlow,
# StarDist, napari and Qt as on every other system, so the counts are the same, with IRIS and its
# compiled steps (iris-fast) already in it. It is the IRIS of that release, not of the commit the
# flake is at (that one is the package iris-pixi, nix/iris.nix).
#
# Linux: the bundle's programs name their loader as /lib64/ld-linux-x86-64.so.2, which a NixOS
# does not have. Here each is given Nix's loader instead (patchelf), so IRIS runs on a NixOS as
# it is: no nix-ld and no FHS environment. The bundle brings every library it uses except the C
# library, which is then Nix's, and the graphics driver (see the launcher).
{
  lib,
  stdenv,
  fetchurl,
  unzip,
  patchelf,
  cacert,
  mesa,
  writeShellApplication,
  symlinkJoin,
  coreutils,
  bundles, # nix/bundles.json: the release, and for each system its bundle's address and hash
  share, # the desktop entry and the icon (nix/share.nix)
}:
let
  system = stdenv.hostPlatform.system;
  isLinux = stdenv.hostPlatform.isLinux;
  inherit (bundles) version;
  drivers = mesa.drivers or mesa;

  # The bundle, unpacked: lib/iris/env is the environment, lib/iris/activate.sh puts it on the
  # PATH, share/iris/stardist-models is the pretrained model.
  environment = stdenv.mkDerivation {
    pname = "iris-environment";
    inherit version;
    src = fetchurl { inherit (bundles.${system}) url hash; };
    nativeBuildInputs = [ unzip ] ++ lib.optionals isLinux [ patchelf ];
    dontUnpack = true;
    dontConfigure = true;
    dontBuild = true;
    # (as unpacked: the fixup would strip and rewrite 7 GB of programs that are right already)
    dontFixup = true;
    installPhase = ''
      runHook preInstall
      export HOME="$TMPDIR"
      # (the unpacker sets up a web client it never uses here, and stops if it finds no certificates)
      export SSL_CERT_FILE="${cacert}/etc/ssl/certs/ca-bundle.crt"
      mkdir -p bundle packed "$out/lib/iris" "$out/share/iris"
      unzip -q "$src" -d bundle
      cp -R bundle/*/stardist-models "$out/share/iris/"

      # The bundle's installer (iris-env.sh) is its unpacker and the packed environment in one
      # file. The unpacker installs the conda packages, then starts the environment's Python to
      # install the rest (IRIS itself among them): that Python has no loader here yet. So the
      # two are taken apart: the conda packages now, the rest below, once Python can start.
      sh=$(echo bundle/*/iris-env.sh)
      begin=$(grep -anm 1 "^@@END_HEADER@@" "$sh" | cut -d: -f1)
      end=$(grep -anm 1 "^@@END_ARCHIVE@@" "$sh" | cut -d: -f1)
      sed -n "$((begin + 2)),$((end - 1))p" "$sh" | base64 -d | tar x -C packed
      sed -n "$((end + 1)),\$p" "$sh" | base64 -d > pixi-unpack
      chmod +x pixi-unpack
      rm -rf bundle
      mv packed/pypi wheels
      sed -i '/^  - pip:$/,$d' packed/environment.yml
      tar cf conda.tar -C packed .
      rm -rf packed
      # (it needs no network: every package is in the file)
      ./pixi-unpack conda.tar -o "$out/lib/iris" -s bash -q
      rm -f conda.tar pixi-unpack
    ''
    + lib.optionalString isLinux ''

      # every program of the environment gets Nix's loader
      patched=0
      while IFS= read -r -d "" f; do
        if patchelf --print-interpreter "$f" >/dev/null 2>&1; then
          if patchelf --set-interpreter "${stdenv.cc.bintools.dynamicLinker}" "$f"; then
            patched=$((patched + 1))
          else
            echo "IRIS: not given Nix's loader: $f"
          fi
        fi
      done < <(find "$out/lib/iris/env" -type f -perm -u+x -print0)
      echo "IRIS: $patched programs were given Nix's loader"
    ''
    + ''

      # the packages that are not conda's, IRIS among them (wheels: nothing is built or downloaded)
      "$out/lib/iris/env/bin/python" -m pip install --no-index --no-deps --no-compile --no-cache-dir \
        --disable-pip-version-check --quiet wheels/*.whl
      rm -rf wheels

      # the store cannot be written to later: Python's compiled files are made now (a start is
      # slower without them; a file that does not compile is one IRIS never imports)
      "$out/lib/iris/env/bin/python" -m compileall -q -j 0 "$out"/lib/iris/env/lib/python3*/site-packages >/dev/null 2>&1 || true
      runHook postInstall
    '';
    # it starts here, where there is no /lib64 and nothing of a home folder
    doInstallCheck = true;
    installCheckPhase = ''
      (
        export HOME="$TMPDIR" QT_QPA_PLATFORM=offscreen
        set +u
        . "$out/lib/iris/activate.sh"
        python -P -m iris --version
        python -P -c "import iris_fast, labdomain, lablink, stardist, napari"
      )
    '';
    meta.sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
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

      # the pretrained StarDist model, where StarDist looks for it, so no run needs the internet
      # (kept if already there, as the other installers do)
      models="''${KERAS_HOME:-$HOME/.keras}/models"
      if [ ! -e "$models/StarDist2D/2D_versatile_fluo" ]; then
        if mkdir -p "$models"; then
          cp -R --no-preserve=mode,ownership ${environment}/share/iris/stardist-models/StarDist2D "$models/" || true
        fi
      fi
    ''
    + lib.optionalString isLinux ''

      # The graphics driver is the one thing the bundle leaves to the computer. Nix's loader does
      # not look in /usr/lib, so it is named: the system's own on a NixOS, then Nix's Mesa (which
      # draws on any computer, in software if it must). IRIS_NIX_GL=system or mesa takes one only.
      gl=""
      vendors=""
      dri=""
      if [ "''${IRIS_NIX_GL:-}" != mesa ] && [ -d /run/opengl-driver/lib ]; then
        gl="/run/opengl-driver/lib"
        vendors="/run/opengl-driver/share/glvnd/egl_vendor.d"
        dri="/run/opengl-driver/lib/dri"
      fi
      if [ "''${IRIS_NIX_GL:-}" != system ]; then
        gl="''${gl:+$gl:}${drivers}/lib"
        vendors="''${vendors:+$vendors:}${drivers}/share/glvnd/egl_vendor.d"
        dri="''${dri:+$dri:}${drivers}/lib/dri"
      fi
      export LD_LIBRARY_PATH="''${LD_LIBRARY_PATH:+$LD_LIBRARY_PATH:}$gl"
      export __EGL_VENDOR_LIBRARY_DIRS="''${__EGL_VENDOR_LIBRARY_DIRS:+$__EGL_VENDOR_LIBRARY_DIRS:}$vendors"
      export LIBGL_DRIVERS_PATH="''${LIBGL_DRIVERS_PATH:+$LIBGL_DRIVERS_PATH:}$dri"
      # a NixOS keeps its fonts where the bundle's fontconfig does not look
      if [ -e /etc/NIXOS ] && [ -e /etc/fonts/fonts.conf ] && [ -z "''${FONTCONFIG_FILE:-}" ]; then
        export FONTCONFIG_FILE=/etc/fonts/fonts.conf
      fi
    ''
    + ''

      set +u
      # shellcheck disable=SC1091
      . ${environment}/lib/iris/activate.sh
      set -u
      exec python -P -m iris "$@"
    '';
  };
in
symlinkJoin {
  name = "iris-${version}";
  paths = [
    launcher
    share
  ];
  passthru = { inherit environment; };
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
