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
            (root / "data/status.json").write_text(json.dumps({"schema_version":1,"providers":[{"id":"test"}],"incidents":[]}))

            def stage():
                with redirect_stdout(io.StringIO()):
                    dest = build.build(root)
                html = (dest / "index.html").read_text()
                return dict(re.findall(r'(assets/[^?]+)\?v=([a-f0-9]+)', html))

            first = stage()
            self.assertEqual(set(first), {"assets/app.js", "assets/style.css"})
            self.assertIn("layout.css?v=", (root / "dist/assets/style.css").read_text())
            self.assertEqual(first, stage())

            (root / "assets/app.js").write_text("console.log('second release');")
            changed_script = stage()
            self.assertNotEqual(first["assets/app.js"], changed_script["assets/app.js"])
            self.assertEqual(first["assets/style.css"], changed_script["assets/style.css"])

            (root / "assets/layout.css").write_text("body{margin:10px}")
            changed_layout = stage()
            self.assertNotEqual(first["assets/style.css"], changed_layout["assets/style.css"])
            self.assertEqual(changed_script["assets/app.js"], changed_layout["assets/app.js"])
            self.assertNotIn("?v=", (root / "index.html").read_text())


if __name__ == "__main__":
    unittest.main()
