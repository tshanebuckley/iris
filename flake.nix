{
  description = "IRIS (Image Reasoning and Interpretation System): nuclear segmentation, counting and HSV-1 infection scoring";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  # nix run github:tshanebuckley/iris            start the app (the first run installs its environment)
  # nix run github:tshanebuckley/iris -- run     any iris command
  # nix profile install github:tshanebuckley/iris   the `iris` command, a desktop entry and the icon
  # nix develop                                  a shell with the pixi that IRIS's lock file was written with
  # See docs/install.md (Nix). nix/iris.nix says how the package works.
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

      packagesFor =
        pkgs:
        let
          pixi = pkgs.callPackage ./nix/pixi.nix { };
          iris = pkgs.callPackage ./nix/iris.nix {
            inherit pixi version;
            src = self;
          };
        in
        {
          inherit pixi iris;
          default = iris;
        }
        // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
          # for a NixOS without nix-ld: the same, inside an FHS environment
          iris-fhs = iris.override { fhs = true; };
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
