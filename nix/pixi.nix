# pixi, the program that installs IRIS's environment: the release the lock file was written with
# (and CI uses: `pixi-version` in .github/workflows). nixpkgs' own pixi may be older or newer than
# pixi.lock's format, so IRIS on Nix does not depend on which nixpkgs it is built from.
# tests/test_nix.py fails when this version and the workflows' differ.
{
  lib,
  stdenvNoCC,
  fetchurl,
}:
let
  version = "0.87.0";
  assets = {
    x86_64-linux = {
      name = "x86_64-unknown-linux-musl";
      hash = "sha256-ixAfYPzXo3kuV4j5JHf55dd6t6pX8wqyXiRPv3usaqc=";
    };
    aarch64-darwin = {
      name = "aarch64-apple-darwin";
      hash = "sha256-eIOFHB5ELRN0Wzocg8GKdghp5VUZ5uhRd8NZ+vSNKfE=";
    };
  };
  system = stdenvNoCC.hostPlatform.system;
  asset = assets.${system} or (throw "IRIS has no environment for ${system} (pixi.toml: linux-64, osx-arm64)");
in
stdenvNoCC.mkDerivation {
  pname = "pixi";
  inherit version;

  src = fetchurl {
    url = "https://github.com/prefix-dev/pixi/releases/download/v${version}/pixi-${asset.name}.tar.gz";
    inherit (asset) hash;
  };

  # the archive holds one file, `pixi` (statically linked on Linux: nothing to patch)
  sourceRoot = ".";
  dontConfigure = true;
  dontBuild = true;
  dontStrip = true;

  installPhase = ''
    runHook preInstall
    install -Dm755 pixi $out/bin/pixi
    runHook postInstall
  '';

  meta = {
    description = "Package manager that installs IRIS's environment (the release pixi.lock was written with)";
    homepage = "https://pixi.sh";
    license = lib.licenses.bsd3;
    platforms = builtins.attrNames assets;
    mainProgram = "pixi";
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
}
