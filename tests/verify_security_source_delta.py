"""Verify development source against the frozen, hash-checked R53 public tree.

The historical RELEASE.json, PUBLIC_MANIFEST.json and package manifests are
unchanged: an amended Python/C# source is NOT the published R53 binary. Run
the original complete public-tree verifier on an exact pinned Git snapshot,
then require a separate explicit SHA256 manifest for every current-tree delta.
No installer, network, service or privileged command is executed here.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "4b7f60b473f5e432b3ba6004b85c09b5223e0bde"
LEDGER = "SECURITY_SOURCE_DELTA.json"
FROZEN = (
    "RELEASE.json",
    "PUBLIC_MANIFEST.json",
    "app/manifest.json",
    "windows/standalone/MANIFEST.json",
    "gateway/manifest.json",
    "crossplatform/MANIFEST.json",
    "windows/standalone/FreeNetHub.exe",
)
SAFE_EXTENSIONS = (".py", ".cs", ".ps1", ".yml", ".yaml")
MANDATORY = ("app/engine.py", "windows/standalone/FreeNetHubShell.cs")


def git(*args: str, binary: bool = False) -> str | bytes:
    out = subprocess.check_output(("git",) + args, cwd=ROOT)
    return out if binary else out.decode("utf-8").strip()


def candidate_sha(path: str) -> tuple[int, str]:
    target = ROOT / path
    if not target.is_file() or target.is_symlink():
        raise RuntimeError("DELTA_FILE_NOT_REGULAR:" + path)
    # Git's own clean filter, same as the existing R53 public-tree verifier.
    oid = git("hash-object", "-w", "--path=" + path, str(target))
    data = git("cat-file", "blob", oid, binary=True)
    return len(data), hashlib.sha256(data).hexdigest().upper()


def verify_delta() -> None:
    ledger_path = ROOT / LEDGER
    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    if set(data) != {"schema", "baseCommit", "status", "files"}:
        raise RuntimeError("DELTA_SCHEMA_UNKNOWN")
    if (data["schema"] != 1 or data["baseCommit"] != BASE or
            data["status"] != "UNRELEASED_SECURITY_SOURCE_ONLY"):
        raise RuntimeError("DELTA_CANNOT_REDEFINE_RELEASE")
    subprocess.run(("git", "merge-base", "--is-ancestor", BASE, "HEAD"),
                   cwd=ROOT, check=True)
    for file in FROZEN:
        before = git("show", BASE + ":" + file, binary=True)
        after = (ROOT / file).read_bytes()
        # Git canonical source bytes must remain the same; do not silently
        # 'recalculate' any historical release, binary or package digest.
        if before != after:
            raise RuntimeError("FROZEN_R53_MUTATION:" + file)

    diff = git("diff", "--no-renames", "--name-status", "-z", BASE, "HEAD", binary=True)
    tokens = [x.decode("utf-8") for x in diff.split(b"\0") if x]
    if len(tokens) % 2:
        raise RuntimeError("DELTA_GIT_DIFF_PARSE_FAILED")
    changed: set[str] = set()
    for status, path in zip(tokens[::2], tokens[1::2]):
        if status not in ("A", "M") or path in changed:
            raise RuntimeError("DELTA_UNSAFE_GIT_CHANGE:" + status + ":" + path)
        changed.add(path)
    if LEDGER not in changed:
        raise RuntimeError("DELTA_LEDGER_UNTRACKED")

    rows = data["files"]
    if not isinstance(rows, list) or not 3 <= len(rows) <= 32:
        raise RuntimeError("DELTA_FILE_COUNT_INVALID")
    recorded: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"file", "bytes", "sha256"}:
            raise RuntimeError("DELTA_FILE_RECORD_INVALID")
        name = row["file"]
        if (not isinstance(name, str) or not name or
            name.startswith("/") or "\\" in name or ".." in Path(name).parts or
            not name.endswith(SAFE_EXTENSIONS) or name in FROZEN or name == LEDGER or
            name in recorded):
            raise RuntimeError("DELTA_FILE_IDENTITY_INVALID:" + str(name))
        if (not isinstance(row["bytes"], int) or row["bytes"] < 1 or
            not isinstance(row["sha256"], str) or
            re.fullmatch("[0-9A-F]{64}", row["sha256"]) is None):
            raise RuntimeError("DELTA_FILE_DIGEST_FORMAT_INVALID:" + name)
        measured = candidate_sha(name)
        if measured != (row["bytes"], row["sha256"]):
            raise RuntimeError("DELTA_FILE_DIGEST_MISMATCH:" + name)
        recorded.add(name)
    if set(MANDATORY) - recorded:
        raise RuntimeError("DELTA_SECURITY_ROOT_NOT_PRESENT")
    if changed != recorded | {LEDGER}:
        raise RuntimeError("DELTA_UNREVIEWED_SOURCE_CHANGE:" +
                           ",".join(sorted(changed ^ (recorded | {LEDGER}))))

    # The original historical verifier is retained intact, and must PASS in
    # its own isolated, exact source tree. Worktree parent is newly owned.
    with tempfile.TemporaryDirectory(prefix="fnh-r53-frozen-audit-") as outer:
        target = str(Path(outer) / "historical")
        attached = False
        try:
            subprocess.run(("git", "worktree", "add", "--detach", target, BASE),
                           cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
            attached = True
            subprocess.run((sys.executable, str(Path(target) / "tests" /
                                                "verify_public_tree.py")),
                           cwd=target, check=True)
        finally:
            if attached:
                subprocess.run(("git", "worktree", "remove", "--force", target),
                               cwd=ROOT, check=True)
    print("FNH_R53_FROZEN_PUBLIC_TREE_AND_CURRENT_SECURITY_SOURCE_DELTA_PASS "
          "HISTORICAL_MANIFESTS_UNCHANGED NO_PROMOTE CHANGED_FILES=" +
          str(len(recorded)))


if __name__ == "__main__":
    try:
        verify_delta()
    except (ValueError, OSError, subprocess.CalledProcessError, RuntimeError) as exc:
        print("FNH_SECURITY_SOURCE_DELTA_FAIL " + str(exc), file=sys.stderr)
        sys.exit(1)
