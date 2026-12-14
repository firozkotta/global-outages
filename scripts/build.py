#!/usr/bin/env python3
"""Stage an allowlisted static artifact, excluding repository/config/test files."""
import hashlib
import json
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]


def asset_version(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def build(root=ROOT):
    snapshot = json.loads((root / "data/status.json").read_text())
    assert snapshot["schema_version"] == 1 and snapshot["providers"], "A real scanner snapshot is required"
    assert len({i["id"] for i in snapshot["incidents"]}) == len(snapshot["incidents"]), "Duplicate incident IDs"
    dest = root / "dist"
    dest.mkdir(exist_ok=True)
    shutil.copytree(root / "assets", dest / "assets", dirs_exist_ok=True)
    # A new HTML response must not reuse JavaScript or CSS from an older release.
    # Version the CSS dependency first, then hash the resulting top-level assets.
    style = dest / "assets/style.css"
    style.write_text(style.read_text().replace("url('./layout.css')", f"url('./layout.css?v={asset_version(dest / 'assets/layout.css')}')"))
    html = (root / "index.html").read_text()
    html = re.sub(r'(src|href)="(assets/[^"?]+)"', lambda match: f'{match[1]}="{match[2]}?v={asset_version(dest / match[2])}"', html)
    (dest / "index.html").write_text(html)
    (dest / "data").mkdir(exist_ok=True)
    shutil.copy2(root / "data/status.json", dest / "data/status.json")
    (dest / ".nojekyll").touch()
    print(f"Staged static dashboard with {len(snapshot['providers'])} providers and {len(snapshot['incidents'])} retained records in {dest}")
    return dest


if __name__ == "__main__":
    build()
