from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import tempfile
import unittest

from scripts import build


class AssetVersionTests(unittest.TestCase):
    def test_asset_urls_change_only_when_their_content_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            (root / "data").mkdir()
            (root / "assets/app.js").write_text("console.log('first release');")
            (root / "assets/layout.css").write_text("body{margin:0}")
            (root / "assets/style.css").write_text("@import url('./layout.css');")
            (root / "index.html").write_text('<link href="assets/style.css"><script src="assets/app.js"></script>')
            snapshot = {"schema_version":1,"providers":[{"id":"test"}],"incidents":[],
                        "generated_at":"2026-01-01T00:00:00Z", "scan_status":"partial",
                        "next_expected_scan":"2026-01-01T00:07:00Z"}
            (root / "data/status.json").write_text(json.dumps(snapshot))

            def stage():
                with redirect_stdout(io.StringIO()):
                    dest = build.build(root)
                html = (dest / "index.html").read_text()
                return dict(re.findall(r'(assets/[^?]+)\?v=([a-f0-9]+)', html))

            first = stage()
            self.assertEqual(set(first), {"assets/app.js", "assets/style.css"})
            self.assertIn("layout.css?v=", (root / "dist/assets/style.css").read_text())
            self.assertEqual(first, stage())
            heartbeat = json.loads((root / "dist/data/heartbeat.json").read_text())
            self.assertEqual(heartbeat, {"schema_version":1,"generated_at":snapshot["generated_at"],
                             "next_expected_scan":snapshot["next_expected_scan"],
                             "scan_status":"partial","provider_count":1})
            self.assertEqual(json.loads((root / "dist/data/status.json").read_text()), snapshot)
            self.assertLess((root / "dist/data/heartbeat.json").stat().st_size, 1024)

            (root / "assets/app.js").write_text("console.log('second release');")
            changed_script = stage()
            self.assertNotEqual(first["assets/app.js"], changed_script["assets/app.js"])
            self.assertEqual(first["assets/style.css"], changed_script["assets/style.css"])

            (root / "assets/layout.css").write_text("body{margin:10px}")
            changed_layout = stage()
            self.assertNotEqual(first["assets/style.css"], changed_layout["assets/style.css"])
            self.assertEqual(changed_script["assets/app.js"], changed_layout["assets/app.js"])
            self.assertNotIn("?v=", (root / "index.html").read_text())

            snapshot["generated_at"] = "2026-01-01T00:00:00"
            (root / "data/status.json").write_text(json.dumps(snapshot))
            with self.assertRaisesRegex(AssertionError, "timezone"):
                stage()


if __name__ == "__main__":
    unittest.main()
