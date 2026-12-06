"""Sanctioned non-destructive GitHub REST & Release uploader supporting standard OS TLS and proxy CA."""

from __future__ import annotations

import argparse
import mimetypes
import os
import subprocess
from pathlib import Path

import httpx


def _get_gh_token() -> str:
    env_tok = (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True, timeout=8.0)
        return out.strip()
    except Exception:
        return ""


def _headers(token: str, content_type: str = "application/vnd.github+json") -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": content_type,
        "User-Agent": "SoonyReleaseSync/1.4",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default=r"D:\Soony")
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
        if nf.exists():
            notes_body = nf.read_text(encoding="utf-8")

    token = _get_gh_token()
    if not token:
        print("GITHUB_AUTH_REQUIRED: Run 'gh auth login -h github.com -p https -w' first.")
        return 3

    repo_dir = Path(args.repo_dir).resolve()
    api_base = "https://api.github.com"

    with httpx.Client(timeout=30.0) as hc:
        u_resp = hc.get(f"{api_base}/user", headers=_headers(token))
        if u_resp.status_code != 200:
            print(f"GITHUB_AUTH_ERROR: /user HTTP {u_resp.status_code}")
            return 3
        owner = str((u_resp.json() or {}).get("login") or "").strip()
        if not owner:
            print("GITHUB_AUTH_ERROR: missing GitHub login")
            return 3

        repo_url = f"https://github.com/{owner}/{args.repo_name}.git"
        r_chk = hc.get(f"{api_base}/repos/{owner}/{args.repo_name}", headers=_headers(token))
        if r_chk.status_code == 404:
            c_resp = hc.post(
                f"{api_base}/user/repos",
                headers=_headers(token),
                json={
                    "name": args.repo_name,
                    "description": "Soony (سوني) — Personal Windows AI Desktop Assistant & Autonomous Self-Learner",
                    "private": bool(args.private),
                    "has_issues": True,
                    "has_wiki": False,
                },
            )
            if c_resp.status_code not in (200, 201):
                print(f"REPO_CREATE_FAILED: HTTP {c_resp.status_code}: {c_resp.text[:220]}")
                return 1
            print(f"GITHUB_REPO_CREATED=https://github.com/{owner}/{args.repo_name}", flush=True)
        elif r_chk.status_code >= 400:
            print(f"REPO_CHECK_FAILED: HTTP {r_chk.status_code}: {r_chk.text[:200]}")
            return 1

    # Ensure remote origin points cleanly to https://github.com/<owner>/<repo>.git
    cur_rem = subprocess.run(
        ["git", "-C", str(repo_dir), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
    )
    if cur_rem.returncode != 0 or not cur_rem.stdout.strip():
        subprocess.run(["git", "-C", str(repo_dir), "remote", "add", "origin", repo_url], check=True)
    elif args.repo_name not in cur_rem.stdout:
        subprocess.run(["git", "-C", str(repo_dir), "remote", "set-url", "origin", repo_url], check=True)

    # Non-destructive push only (never --force on commits or existing tags)
    push_main = subprocess.run(
        ["git", "-C", str(repo_dir), "push", "-u", "origin", "main"],
        capture_output=True,
        text=True,
        timeout=90.0,
    )
    if push_main.returncode != 0:
        print(f"GIT_PUSH_MAIN_FAILED: {push_main.stderr.strip()[:300]}")
        return 1

    push_tag = subprocess.run(
        ["git", "-C", str(repo_dir), "push", "origin", args.tag],
        capture_output=True,
        text=True,
        timeout=60.0,
    )
    if push_tag.returncode != 0:
        print(f"GIT_PUSH_TAG_FAILED: {push_tag.stderr.strip()[:300]}")
        return 1

    with httpx.Client(timeout=httpx.Timeout(30.0, write=1800.0, read=300.0)) as hc:
        rel_get = hc.get(
            f"{api_base}/repos/{owner}/{args.repo_name}/releases/tags/{args.tag}",
            headers=_headers(token),
        )
        if rel_get.status_code == 200:
            print(f"RELEASE_ALREADY_EXISTS: {args.tag} preserved untouched; pick a new tag.")
            return 1

        rel_create = hc.post(
            f"{api_base}/repos/{owner}/{args.repo_name}/releases",
            headers=_headers(token),
            json={
                "tag_name": args.tag,
                "target_commitish": "main",
                "name": f"Soony {args.tag}",
                "body": notes_body,
                "draft": False,
                "prerelease": False,
            },
        )
        if rel_create.status_code not in (200, 201):
            print(f"RELEASE_CREATE_FAILED: HTTP {rel_create.status_code}: {rel_create.text[:240]}")
            return 1
        rel_data = rel_create.json()

        upload_tpl = str(rel_data.get("upload_url") or "")
        upload_base = upload_tpl.split("{", 1)[0]

        for raw_asset in args.assets:
            ap_file = Path(raw_asset)
            if not ap_file.exists() or not ap_file.is_file():
                continue
            sz = ap_file.stat().st_size
            ext = ap_file.suffix.lower()
            if ext == ".zip":
                ctype = "application/zip"
            elif ext in {".exe", ".msi", ".bin"}:
                ctype = "application/octet-stream"
            else:
                ctype = mimetypes.guess_type(ap_file.name)[0] or "application/octet-stream"
            print(f"UPLOADING={ap_file.name} BYTES={sz} MIME={ctype}...", flush=True)
            hdrs = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": ctype,
                "Content-Length": str(sz),
                "User-Agent": "SoonyReleaseSync/1.4",
            }

            def _iter_chunks(path_obj: Path, chunk_size: int = 1024 * 1024):
                with path_obj.open("rb") as fh:
                    while True:
                        blk = fh.read(chunk_size)
                        if not blk:
                            break
                        yield blk

            up_r = hc.post(
                f"{upload_base}?name={ap_file.name}",
                headers=hdrs,
                content=_iter_chunks(ap_file),
            )
            if up_r.status_code not in (200, 201):
                print(f"ASSET_UPLOAD_FAILED ({ap_file.name}): HTTP {up_r.status_code}: {up_r.text[:220]}", flush=True)
                return 1
            print(f"ASSET_UPLOADED={ap_file.name} BYTES={sz}", flush=True)

    print(f"GITHUB_RELEASE_PUSHED={args.tag} URL=https://github.com/{owner}/{args.repo_name}/releases/tag/{args.tag}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
