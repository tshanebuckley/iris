# devenv (https://devenv.sh): `devenv shell` gives the pixi that IRIS's lock file was written with,
# and IRIS's own environment once `pixi install` has made it. The same shell as `nix develop`.
{ pkgs, ... }:
let
  pixi = pkgs.callPackage ./nix/pixi.nix { };
in
{
  packages = [ pixi ];

  enterShell = ''
    if [ -d .pixi/envs/default ]; then
      eval "$(pixi shell-hook)"
    else
      echo "IRIS: run 'pixi install' once (then 'pixi run test', 'pixi run iris gui'); see CONTRIBUTING.md"
    fi
  '';

  # devenv test
  enterTest = ''
    pixi run lint
  '';
}
