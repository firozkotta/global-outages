#!/usr/bin/env python3
"""Persist JSON state on an independent Git branch using ordinary, nonforce Git.

This avoids editing main or checking out another branch inside the build. The
workflow serializes writers. Every persistence error fails the workflow.
"""
import argparse
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REF = "refs/heads/outage-data"


def git(*args, input=None):
    return subprocess.run(["git", *args], cwd=ROOT, input=input, capture_output=True, check=True).stdout.decode().strip()


def restore():
    # --exit-code distinguishes an absent branch (2) from a failed request.
    result = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", "origin", REF], cwd=ROOT, capture_output=True)
    if result.returncode == 2:
        print("No saved data branch yet; using the committed bootstrap snapshot.")
        return
    if result.returncode:
        raise RuntimeError("Could not check data branch; refusing to reset history")
    git("fetch", "--no-tags", "origin", f"{REF}:refs/remotes/origin/outage-data")
    for name in ("status.json", "history.json"):
        value = git("show", f"refs/remotes/origin/outage-data:{name}")
        (ROOT / "data" / name).write_text(value + "\n")
    print("Restored the last persisted scan.")


def save():
    blobs = []
    for name in ("history.json", "status.json"):
        sha = git("hash-object", "-w", str(ROOT / "data" / name))
        blobs.append(f"100644 blob {sha}\t{name}\n")
    tree = git("mktree", input="".join(blobs).encode())
    parent = subprocess.run(["git", "rev-parse", "--verify", "refs/remotes/origin/outage-data"], cwd=ROOT, capture_output=True)
    args = ["commit-tree", tree]
    if parent.returncode == 0:
        args.extend(["-p", parent.stdout.decode().strip()])
    os.environ.update(GIT_AUTHOR_NAME="github-actions[bot]", GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com", GIT_COMMITTER_NAME="github-actions[bot]", GIT_COMMITTER_EMAIL="41898282+github-actions[bot]@users.noreply.github.com")
    commit = git(*args, input=b"Update public outage snapshot [skip ci]\n")
    git("push", "origin", f"{commit}:{REF}")
    print("Persisted scan to outage-data:", commit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["restore", "save"])
    args = parser.parse_args()
    restore() if args.action == "restore" else save()
