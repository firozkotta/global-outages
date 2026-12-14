#!/usr/bin/env python3
"""Stage an allowlisted static artifact, excluding repository/config/test files."""
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def build():
    snapshot = json.loads((ROOT / "data/status.json").read_text())
    assert snapshot["schema_version"] == 1 and snapshot["providers"], "A real scanner snapshot is required"
    assert len({i["id"] for i in snapshot["incidents"]}) == len(snapshot["incidents"]), "Duplicate incident IDs"
    dest = ROOT / "dist"
    dest.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "index.html", dest / "index.html")
    shutil.copytree(ROOT / "assets", dest / "assets", dirs_exist_ok=True)
    (dest / "data").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "data/status.json", dest / "data/status.json")
    (dest / ".nojekyll").touch()
    print(f"Staged static dashboard with {len(snapshot['providers'])} providers and {len(snapshot['incidents'])} retained records in {dest}")


if __name__ == "__main__":
    build()
