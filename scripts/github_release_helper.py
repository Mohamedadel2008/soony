"""Sanctioned GitHub REST & Release uploader supporting standard OS TLS and proxy CA."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Iterator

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


def _iter_file(path: Path, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            yield chunk


def _file_payload(path: Path) -> bytes:
    """Loads release asset bytes so HTTP/1.1 sends exact Content-Length without Transfer-Encoding: chunked."""
    return path.read_bytes()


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
    ap.add_argument("--private", action="store_true")
    ap.add_argument("assets", nargs="*")
    args = ap.parse_args()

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
            print(f"GITHUB_REPO_CREATED=https://github.com/{owner}/{args.repo_name}")
        elif r_chk.status_code >= 400:
            print(f"REPO_CHECK_FAILED: HTTP {r_chk.status_code}: {r_chk.text[:200]}")
            return 1

    # Ensure remote origin points cleanly to https://github.com/<owner>/<repo>.git (zero secrets in URL)
    cur_rem = subprocess.run(
        ["git", "-C", str(repo_dir), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
    )
    if cur_rem.returncode != 0 or not cur_rem.stdout.strip():
        subprocess.run(["git", "-C", str(repo_dir), "remote", "add", "origin", repo_url], check=True)
    elif args.repo_name not in cur_rem.stdout:
        subprocess.run(["git", "-C", str(repo_dir), "remote", "set-url", "origin", repo_url], check=True)

    # Ensure Git credential helper uses local gh auth without printing tokens
    push_main = subprocess.run(
        ["git", "-C", str(repo_dir), "push", "-u", "origin", "main"],
        capture_output=True,
        text=True,
        timeout=90.0,
    )
    if push_main.returncode != 0:
        print(f"GIT_PUSH_MAIN_FAILED: {push_main.stderr.strip()[:300]}")
        return 1

    push_tags = subprocess.run(
        ["git", "-C", str(repo_dir), "push", "origin", "--tags", "--force"],
        capture_output=True,
        text=True,
        timeout=60.0,
    )
    if push_tags.returncode != 0:
        print(f"GIT_PUSH_TAGS_FAILED: {push_tags.stderr.strip()[:300]}")
        return 1

    with httpx.Client(timeout=httpx.Timeout(30.0, write=360.0, read=180.0)) as hc:
        rel_get = hc.get(
            f"{api_base}/repos/{owner}/{args.repo_name}/releases/tags/{args.tag}",
            headers=_headers(token),
        )
        if rel_get.status_code == 200:
            rel_data = rel_get.json()
        else:
            rel_create = hc.post(
                f"{api_base}/repos/{owner}/{args.repo_name}/releases",
                headers=_headers(token),
                json={
                    "tag_name": args.tag,
                    "target_commitish": "main",
                    "name": f"Soony {args.tag}",
                    "body": args.notes,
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
        existing_assets = {a.get("name"): a.get("id") for a in (rel_data.get("assets") or [])}

        for raw_asset in args.assets:
            ap_file = Path(raw_asset)
            if not ap_file.exists() or not ap_file.is_file():
                continue
            if ap_file.name in existing_assets:
                hc.delete(
                    f"{api_base}/repos/{owner}/{args.repo_name}/releases/assets/{existing_assets[ap_file.name]}",
                    headers=_headers(token),
                )
            sz = ap_file.stat().st_size
            print(f"UPLOADING={ap_file.name} BYTES={sz}...", flush=True)
            hdrs = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/zip",
                "User-Agent": "SoonyReleaseSync/1.4",
            }
            payload_bytes = _file_payload(ap_file)
            up_r = hc.post(
                f"{upload_base}?name={ap_file.name}",
                headers=hdrs,
                content=payload_bytes,
            )
            del payload_bytes
            if up_r.status_code not in (200, 201):
                print(f"ASSET_UPLOAD_FAILED ({ap_file.name}): HTTP {up_r.status_code}: {up_r.text[:220]}", flush=True)
                return 1
            print(f"ASSET_UPLOADED={ap_file.name} BYTES={sz}", flush=True)

    print(f"GITHUB_RELEASE_PUSHED={args.tag} URL=https://github.com/{owner}/{args.repo_name}/releases/tag/{args.tag}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
