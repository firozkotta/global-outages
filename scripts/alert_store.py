"""Independent, serialized alert ledger; no secrets or main-branch edits."""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REF = "refs/heads/outage-alerts"
REMOTE = "refs/remotes/origin/outage-alerts"


def git(*args, input=None, check=True):
    result = subprocess.run(["git", *args], cwd=ROOT, input=input, capture_output=True)
    if check and result.returncode:
        raise RuntimeError("Alert ledger Git operation failed; refusing to lose delivery state")
    return result


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.parent = None

    def restore(self):
        result = git("ls-remote", "--exit-code", "--heads", "origin", REF, check=False)
        if result.returncode == 2:
            return None
        if result.returncode:
            raise RuntimeError("Cannot check alert ledger; stopping to prevent duplicate delivery")
        git("fetch", "--no-tags", "origin", f"{REF}:{REMOTE}")
        self.parent = git("rev-parse", REMOTE).stdout.decode().strip()
        payload = git("show", f"{REMOTE}:notifications.json").stdout
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(payload)
        return self.path

    def save(self):
        blob = git("hash-object", "-w", str(self.path)).stdout.decode().strip()
        tree = git("mktree", input=f"100644 blob {blob}\tnotifications.json\n".encode()).stdout.decode().strip()
        args = ["commit-tree", tree]
        if self.parent:
            args += ["-p", self.parent]
        os.environ.update(GIT_AUTHOR_NAME="github-actions[bot]", GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com", GIT_COMMITTER_NAME="github-actions[bot]", GIT_COMMITTER_EMAIL="41898282+github-actions[bot]@users.noreply.github.com")
        commit = git(*args, input=b"Persist alert delivery ledger [skip ci]\n").stdout.decode().strip()
        # Normal push fails on concurrent changes. Never rewrite a newer ledger.
        git("push", "origin", f"{commit}:{REF}")
        self.parent = commit
