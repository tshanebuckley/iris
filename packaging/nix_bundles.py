"""Record a release's offline bundles for the Nix package (nix/bundles.json), after the release
has its files:

    python packaging/nix_bundles.py v7.0.0 [OWNER/REPO]

The package `iris` of the flake unpacks a release's bundle into the Nix store (nix/bundle.nix).
Nix fetches a file only by its hash, and a release's files exist only after its tag, so the tag's
own flake cannot name them: this writes them down afterwards, in a commit of its own. The hashes
are the SHA-256 GitHub shows for each file (a file without one is downloaded and hashed).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "nix" / "bundles.json"
SYSTEMS = {"x86_64-linux": "linux-64", "aarch64-darwin": "osx-arm64"}  # Nix's name: the bundle's


def _get(url: str):
    headers = {"User-Agent": "iris-nix-bundles", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)  # noqa: S310


def sri(sha256_hex: str) -> str:
    """A SHA-256 as Nix writes it."""
    return "sha256-" + base64.b64encode(bytes.fromhex(sha256_hex)).decode()


def _sha256_of(url: str) -> str:
    digest = hashlib.sha256()
    with _get(url) as r:
        while chunk := r.read(8 * 2**20):
            digest.update(chunk)
    return digest.hexdigest()


def bundles(release: dict) -> dict:
    """What nix/bundles.json holds, from a release as GitHub's API gives it."""
    found: dict = {"tag": release["tag_name"]}
    for system, name in SYSTEMS.items():
        assets = [a for a in release.get("assets", []) if re.fullmatch(rf"iris-.+-{name}\.zip", a["name"])]
        if len(assets) != 1:
            raise SystemExit(f"{release['tag_name']} has no single iris-<version>-{name}.zip (found {len(assets)})")
        asset = assets[0]
        version = asset["name"][len("iris-") : -len(f"-{name}.zip")]
        if found.setdefault("version", version) != version:
            raise SystemExit(f"{release['tag_name']}: its bundles are of different versions")
        digest = asset.get("digest") or ""
        sha = digest.split(":", 1)[1] if digest.startswith("sha256:") else _sha256_of(asset["browser_download_url"])
        found[system] = {"url": asset["browser_download_url"], "hash": sri(sha)}
    return {key: found[key] for key in ("tag", "version", *SYSTEMS)}


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    repo = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("GITHUB_REPOSITORY", "tshanebuckley/iris")
    with _get(f"https://api.github.com/repos/{repo}/releases/tags/{sys.argv[1]}") as r:
        release = json.load(r)
    OUT.write_text(json.dumps(bundles(release), indent=2) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: IRIS {json.loads(OUT.read_text())['version']} ({sys.argv[1]})")


if __name__ == "__main__":
    main()
