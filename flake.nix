{
  description = "IRIS (Image Reasoning and Interpretation System): nuclear segmentation, counting and HSV-1 infection scoring";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  # nix run github:tshanebuckley/iris            start the app (the newest release, ready to run)
  # nix run github:tshanebuckley/iris -- run     any iris command
  # nix profile install github:tshanebuckley/iris   the `iris` command, a desktop entry and the icon
  # nix develop                                  a shell with the pixi that IRIS's lock file was written with
  # nix run github:tshanebuckley/iris#iris-pixi  IRIS as it is at this commit (pixi installs it on the first run)
  # See docs/install.md (Nix). nix/bundle.nix and nix/iris.nix say how the two packages work.
  outputs =
    { self, nixpkgs }:
    let
      inherit (nixpkgs) lib;
      # the systems pixi.toml has an environment for (linux-64, osx-arm64)
      systems = [
        "x86_64-linux"
        "aarch64-darwin"
      ];
      forEach = f: lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      # IRIS's version, from the one place it is written
      versionLine = lib.findFirst (lib.hasPrefix "__version__ = ") ''__version__ = "0"'' (
        lib.splitString "\n" (builtins.readFile ./src/iris/__init__.py)
      );
      version = lib.removeSuffix "\"" (lib.removePrefix "__version__ = \"" versionLine);

      # the release the package iris installs, and its bundles' hashes (packaging/nix_bundles.py writes it)
      bundles = lib.importJSON ./nix/bundles.json;

      packagesFor =
        pkgs:
        let
          pixi = pkgs.callPackage ./nix/pixi.nix { };
          share = pkgs.callPackage ./nix/share.nix {
            inherit version;
            src = self;
          };
          # from source, with pixi: the IRIS of this very commit (its first run installs its environment)
          iris-pixi = pkgs.callPackage ./nix/iris.nix {
            inherit pixi version share;
            src = self;
          };
          # the newest release's bundle, unpacked into the store: nothing to install on the first run
          iris = pkgs.callPackage ./nix/bundle.nix { inherit bundles share; };
        in
        {
          inherit pixi iris iris-pixi;
          default = iris;
        }
        // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
          # iris-pixi inside an FHS environment (for a NixOS without nix-ld; iris itself needs neither)
          iris-fhs = iris-pixi.override { fhs = true; };
        };
    in
    {
      packages = forEach packagesFor;

      apps = forEach (pkgs: {
        default = {
          type = "app";
          program = "${(packagesFor pkgs).iris}/bin/iris";
        };
      });

      devShells = forEach (pkgs: {
        default = pkgs.mkShell {
          packages = [ (packagesFor pkgs).pixi ];
          shellHook = ''
            if [ -d .pixi/envs/default ]; then
              eval "$(pixi shell-hook)"
            else
              echo "IRIS: run 'pixi install' once (then 'pixi run test', 'pixi run iris gui'); see CONTRIBUTING.md"
            fi
          '';
        };
      });
    };
}
