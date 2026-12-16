#!/usr/bin/env python3
"""Stage an allowlisted static artifact, excluding repository/config/test files."""
import hashlib
import json
from datetime import datetime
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
    # A build must never manufacture freshness. The independent watchdog reads
    # this small file instead of downloading the full incident/CVE collection.
    generated = datetime.fromisoformat(snapshot["generated_at"].replace("Z", "+00:00"))
    assert generated.tzinfo is not None, "Scan timestamp must include its timezone"
    heartbeat = {
        "schema_version": 1,
        "generated_at": snapshot["generated_at"],
        "next_expected_scan": snapshot.get("next_expected_scan"),
        "scan_status": snapshot["scan_status"],
        "provider_count": len(snapshot["providers"]),
    }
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
    (dest / "data/heartbeat.json").write_text(json.dumps(heartbeat) + "\n")
    (dest / ".nojekyll").touch()
    print(f"Staged static dashboard with {len(snapshot['providers'])} providers and {len(snapshot['incidents'])} retained records in {dest}")
    return dest


if __name__ == "__main__":
    build()
