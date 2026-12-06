"""Thin compatibility wrapper delegating GitHub release uploads to canonical scripts/release.py."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    from scripts.release import default_repo_dir, upload_github_release
except ImportError:
    _scripts_dir = str(Path(__file__).resolve().parent)
    if _scripts_dir not in sys.path:
        sys.path.insert(0, _scripts_dir)
    from release import default_repo_dir, upload_github_release


def main() -> int:
    ap = argparse.ArgumentParser(description="Compatibility shim for canonical scripts/release.py upload")
    ap.add_argument("--repo-dir", default=str(default_repo_dir()))
    ap.add_argument("--repo-name", default="soony")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--notes", default="Soony AI release")
    ap.add_argument("--notes-file", default="")
    ap.add_argument("--private", action="store_true")
    ap.add_argument("assets", nargs="*")
    args = ap.parse_args()

    notes_body = args.notes
    if args.notes_file:
        nf = Path(args.notes_file)
        if nf.is_file():
            notes_body = nf.read_text(encoding="utf-8-sig")

    return upload_github_release(
        repo_dir=Path(args.repo_dir).resolve(),
        repo_name=args.repo_name,
        tag=args.tag,
        notes_body=notes_body,
        assets=[Path(a) for a in args.assets],
        private=bool(args.private),
        push_git=True,
    )


if __name__ == "__main__":
    raise SystemExit(main())
