"""Canonical non-destructive Soony release packager and GitHub release uploader."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import httpx

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_SENSITIVE_UNSTAGE = (
    "data/settings.json",
    "data/license_codes_50.txt",
    "data/license_codes_150.txt",
    "data/license_codes_*.txt",
    "data/.api_token",
    "data/.runtime.json",
    "data/*.bak",
    "data/*.tmp",
    ".swarm",
    ".swarm-worktrees",
)
_SENSITIVE_EXACT_PREFIXES = (
    "data/settings.json",
    "data/license_codes_50.txt",
    "data/license_codes_150.txt",
    "data/.api_token",
    "data/.runtime.json",
    ".swarm",
)


def default_repo_dir() -> Path:
    """Resolves repository root relative to this script without hardcoded paths."""
    return Path(__file__).resolve().parent.parent


def sanitize_release_text(text: str) -> str:
    """Strips BOM and normalizes CRLF / stray CR artifacts into clean LF text."""
    cleaned = (text or "").lstrip("\ufeff")
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    return cleaned


def _normalize_tag(raw_version: str) -> str:
    v = (raw_version or "").strip()
    if not v:
        return ""
    return v if v.startswith("v") else f"v{v}"


def _parse_semver(tag: str) -> tuple[int, int, int] | None:
    m = _VERSION_RE.match((tag or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _list_git_tags(repo_dir: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), "tag", "-l", "v*"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return []
    tags = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    tags.sort(key=lambda t: _parse_semver(t) or (0, 0, 0))
    return tags


def resolve_next_version(repo_dir: Path, requested: str = "") -> tuple[str, str]:
    """Resolves the next non-colliding vX.Y.Z tag alongside the latest previous tag."""
    existing = _list_git_tags(repo_dir)
    prev_tag = next((t for t in reversed(existing) if _parse_semver(t) is not None), "")

    candidate = _normalize_tag(requested)
    if not candidate:
        version_file = repo_dir / "VERSION"
        if version_file.is_file():
            file_ver = _normalize_tag(version_file.read_text(encoding="utf-8-sig").strip())
            if file_ver and file_ver not in existing:
                candidate = file_ver

    if not candidate:
        if prev_tag:
            sem = _parse_semver(prev_tag)
            if sem:
                candidate = f"v{sem[0]}.{sem[1]}.{sem[2] + 1}"
        if not candidate:
            candidate = "v1.4.8"

    existing_set = set(existing)
    while candidate in existing_set:
        sem = _parse_semver(candidate)
        if sem:
            candidate = f"v{sem[0]}.{sem[1]}.{sem[2] + 1}"
        else:
            stamp = datetime.now(timezone.utc).strftime("%H%M%S")
            candidate = f"{candidate}.{stamp}"

    return candidate, prev_tag


def list_tracked_files(repo_dir: Path) -> list[str]:
    """Returns git-tracked relative paths using POSIX separators, excluding swarm runtime files."""
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), "ls-files", "-z"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git ls-files failed: {proc.stderr.decode('utf-8', 'replace')}")

    paths: list[str] = []
    for raw_entry in proc.stdout.split(b"\x00"):
        if not raw_entry:
            continue
        rel = raw_entry.decode("utf-8", "surrogateescape").replace("\\", "/").lstrip("./")
        if not rel or rel.startswith(_SENSITIVE_EXACT_PREFIXES) or rel.startswith("data/license_codes_") or (rel.startswith("data/") and rel.endswith((".bak", ".tmp"))):
            continue
        full = repo_dir / rel
        if full.is_file():
            paths.append(rel)
    return paths


def build_source_zip(
    repo_dir: Path,
    version_tag: str,
    dest_zip: Path,
) -> tuple[Path, int, list[str]]:
    """Builds a portable source zip with exact relative paths under a top-level soony-vX.Y.Z/ dir."""
    tag = _normalize_tag(version_tag)
    top_dir = PurePosixPath(f"soony-{tag}")
    tracked = list_tracked_files(repo_dir)
    if not tracked:
        raise RuntimeError("No tracked files found via git ls-files.")

    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    if dest_zip.exists():
        dest_zip.unlink()

    entries: list[str] = []
    seen: set[str] = set()
    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in tracked:
            arcname = (top_dir / PurePosixPath(rel)).as_posix()
            if arcname in seen:
                raise RuntimeError(f"Duplicate archive entry detected: {arcname}")
            seen.add(arcname)
            zf.write(repo_dir / rel, arcname=arcname)
            entries.append(arcname)

    return dest_zip, len(entries), entries


def build_packaged_zip(unpacked_dir: Path, version_tag: str, dest_zip: Path) -> Path:
    """Archives an unpacked Windows build directory preserving its directory hierarchy."""
    tag = _normalize_tag(version_tag)
    top_dir = PurePosixPath(f"soony-win-{tag}")
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    if dest_zip.exists():
        dest_zip.unlink()

    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fp in sorted(unpacked_dir.rglob("*")):
            if fp.is_file():
                rel = fp.relative_to(unpacked_dir).as_posix()
                arcname = (top_dir / PurePosixPath(rel)).as_posix()
                zf.write(fp, arcname=arcname)
    return dest_zip


def write_utf8_no_bom(path: Path, content: str) -> None:
    """Writes strictly UTF-8 without BOM and LF line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = sanitize_release_text(content)
    if clean and not clean.endswith("\n"):
        clean += "\n"
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(clean)


def update_versions_manifest(
    manifest_path: Path,
    *,
    version_tag: str,
    message: str,
    details: str,
    rel_zip_path: str,
) -> list[dict[str, Any]]:
    """Updates releases/versions.json cleanly using relative paths and UTF-8 without BOM."""
    history: list[dict[str, Any]] = []
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, list):
                history = [item for item in loaded if isinstance(item, dict)]
        except Exception:
            history = []

    new_entry = {
        "version": _normalize_tag(version_tag),
        "message": sanitize_release_text(message).strip(),
        "details": sanitize_release_text(details).strip(),
        "source_zip": rel_zip_path.replace("\\", "/"),
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(),
    }
    merged = [new_entry] + [
        item for item in history if item.get("version") != new_entry["version"]
    ][:49]
    write_utf8_no_bom(manifest_path, json.dumps(merged, ensure_ascii=False, indent=2))
    return merged


def write_release_notes(
    notes_path: Path,
    *,
    version_tag: str,
    message: str,
    details: str,
    prev_tag: str,
    commit_lines: list[str],
    staged_lines: list[str],
) -> Path:
    """Writes releases/notes-vX.Y.Z.md in UTF-8 without BOM and LF line endings."""
    details_body = sanitize_release_text(details).strip() or sanitize_release_text(message).strip()
    commits_block = "\n".join(f"- {c}" for c in commit_lines) if commit_lines else "- (initial / squashed changes)"
    files_block = "\n".join(f"- `{s}`" for s in staged_lines[:60]) if staged_lines else "- بدون ملفات معدّلة جديدة"
    prev_label = prev_tag or "initial"

    body = (
        f"## Soony {version_tag} — ملخص التحديث\n\n"
        f"**العنوان:** {sanitize_release_text(message).strip()}\n\n"
        f"### ما تم إضافته وتعديله:\n"
        f"{details_body}\n\n"
        f"### سجل الالتزامات منذ الإصدار السابق ({prev_label}):\n"
        f"{commits_block}\n\n"
        f"### الملفات المضافة والمعدلة في هذا الإصدار:\n"
        f"{files_block}\n\n"
        f"> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.\n"
    )
    write_utf8_no_bom(notes_path, body)
    return notes_path


def _get_gh_token() -> str:
    env_tok = (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True, timeout=8.0)
        return out.strip()
    except Exception:
        return ""


def _gh_headers(token: str, content_type: str = "application/vnd.github+json") -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": content_type,
        "User-Agent": "SoonyReleaseSync/1.4",
    }


def upload_github_release(
    *,
    repo_dir: Path,
    repo_name: str,
    tag: str,
    notes_body: str,
    assets: list[Path],
    private: bool = False,
    push_git: bool = True,
) -> int:
    """Runs non-destructive cumulative GitHub push & Release asset upload."""
    token = _get_gh_token()
    if not token:
        print("GITHUB_AUTH_REQUIRED: Run 'gh auth login -h github.com -p https -w' first.")
        return 3

    repo_dir = repo_dir.resolve()
    api_base = "https://api.github.com"

    with httpx.Client(timeout=30.0) as hc:
        u_resp = hc.get(f"{api_base}/user", headers=_gh_headers(token))
        if u_resp.status_code != 200:
            print(f"GITHUB_AUTH_ERROR: /user HTTP {u_resp.status_code}")
            return 3
        owner = str((u_resp.json() or {}).get("login") or "").strip()
        if not owner:
            print("GITHUB_AUTH_ERROR: missing GitHub login")
            return 3

        repo_url = f"https://github.com/{owner}/{repo_name}.git"
        r_chk = hc.get(f"{api_base}/repos/{owner}/{repo_name}", headers=_gh_headers(token))
        if r_chk.status_code == 404:
            c_resp = hc.post(
                f"{api_base}/user/repos",
                headers=_gh_headers(token),
                json={
                    "name": repo_name,
                    "description": "Soony (سوني) — Open-Source Windows Desktop AI Assistant",
                    "private": bool(private),
                    "has_issues": True,
                    "has_wiki": False,
                },
            )
            if c_resp.status_code not in (200, 201):
                print(f"REPO_CREATE_FAILED: HTTP {c_resp.status_code}: {c_resp.text[:220]}")
                return 1
            print(f"GITHUB_REPO_CREATED=https://github.com/{owner}/{repo_name}", flush=True)
        elif r_chk.status_code >= 400:
            print(f"REPO_CHECK_FAILED: HTTP {r_chk.status_code}: {r_chk.text[:200]}")
            return 1

    if push_git:
        cur_rem = subprocess.run(
            ["git", "-C", str(repo_dir), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
        )
        if cur_rem.returncode != 0 or not cur_rem.stdout.strip():
            subprocess.run(["git", "-C", str(repo_dir), "remote", "add", "origin", repo_url], check=True)
        elif repo_name not in cur_rem.stdout:
            subprocess.run(["git", "-C", str(repo_dir), "remote", "set-url", "origin", repo_url], check=True)

        # Strictly non-destructive push: NEVER pass --force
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
            ["git", "-C", str(repo_dir), "push", "origin", tag],
            capture_output=True,
            text=True,
            timeout=60.0,
        )
        if push_tag.returncode != 0:
            print(f"GIT_PUSH_TAG_FAILED: {push_tag.stderr.strip()[:300]}")
            return 1

    with httpx.Client(timeout=httpx.Timeout(30.0, write=1800.0, read=300.0)) as hc:
        existing_rels = hc.get(
            f"{api_base}/repos/{owner}/{repo_name}/releases?per_page=30",
            headers=_gh_headers(token),
        )
        preserved_tags: list[str] = []
        if existing_rels.status_code == 200 and isinstance(existing_rels.json(), list):
            preserved_tags = [
                str(r.get("tag_name") or "") for r in existing_rels.json() if r.get("tag_name")
            ]
        if tag in preserved_tags:
            print(f"RELEASE_ALREADY_EXISTS: {tag} preserved untouched; pick a new tag.")
            return 1

        rel_chk = hc.get(
            f"{api_base}/repos/{owner}/{repo_name}/releases/tags/{tag}",
            headers=_gh_headers(token),
        )
        if rel_chk.status_code == 200:
            print(f"RELEASE_ALREADY_EXISTS: {tag} preserved untouched; pick a new tag.")
            return 1

        if preserved_tags:
            print(f"PRESERVED_EXISTING_RELEASES={','.join(preserved_tags[:10])}", flush=True)

        rel_create = hc.post(
            f"{api_base}/repos/{owner}/{repo_name}/releases",
            headers=_gh_headers(token),
            json={
                "tag_name": tag,
                "target_commitish": "main",
                "name": f"Soony {tag}",
                "body": sanitize_release_text(notes_body),
                "draft": False,
                "prerelease": False,
            },
        )
        if rel_create.status_code not in (200, 201):
            print(f"RELEASE_CREATE_FAILED: HTTP {rel_create.status_code}: {rel_create.text[:240]}")
            return 1
        rel_data = rel_create.json()
        upload_base = str(rel_data.get("upload_url") or "").split("{", 1)[0]

        for ap_file in assets:
            if not ap_file.is_file():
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
            hdrs = _gh_headers(token, content_type=ctype)
            hdrs["Content-Length"] = str(sz)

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

    print(
        f"GITHUB_RELEASE_PUSHED={tag} URL=https://github.com/{owner}/{repo_name}/releases/tag/{tag}",
        flush=True,
    )
    return 0


def _ensure_git_repo_identity(repo_dir: Path) -> None:
    if not (repo_dir / ".git").exists():
        subprocess.run(["git", "-C", str(repo_dir), "init", "-b", "main"], check=True)
    name = subprocess.run(
        ["git", "-C", str(repo_dir), "config", "user.name"],
        capture_output=True,
        text=True,
    )
    if not name.stdout.strip():
        subprocess.run(["git", "-C", str(repo_dir), "config", "user.name", "Soony AI"], check=True)
    email = subprocess.run(
        ["git", "-C", str(repo_dir), "config", "user.email"],
        capture_output=True,
        text=True,
    )
    if not email.stdout.strip():
        subprocess.run(["git", "-C", str(repo_dir), "config", "user.email", "soony@local.mam"], check=True)


def _unstage_sensitive_files(repo_dir: Path) -> None:
    subprocess.run(
        ["git", "-C", str(repo_dir), "rm", "-r", "--cached", "--ignore-unmatch", *_SENSITIVE_UNSTAGE],
        capture_output=True,
        text=True,
    )


def _reset_sensitive_staged(repo_dir: Path) -> None:
    subprocess.run(
        ["git", "-C", str(repo_dir), "reset", "HEAD", "--", *_SENSITIVE_UNSTAGE],
        capture_output=True,
        text=True,
    )


def run_release(args: argparse.Namespace) -> int:
    repo_dir = Path(args.repo_dir).resolve()
    version_tag, prev_tag = resolve_next_version(repo_dir, args.version)

    if args.dry_run or args.zip_only:
        zip_target = Path(args.zip_out) if args.zip_out else (repo_dir / "releases" / f"soony-src-{version_tag}.zip")
        out_zip, count, entries = build_source_zip(repo_dir, version_tag, zip_target)
        inits = [e for e in entries if e.endswith("__init__.py")]
        print(
            f"DRY_RUN_ZIP={out_zip.as_posix()} TAG={version_tag} FILES={count} "
            f"DISTINCT_INITS={len(set(inits))}/{len(inits)}"
        )
        return 0

    _ensure_git_repo_identity(repo_dir)
    _unstage_sensitive_files(repo_dir)

    releases_dir = repo_dir / "releases"
    releases_dir.mkdir(parents=True, exist_ok=True)
    rel_zip_posix = f"releases/soony-src-{version_tag}.zip"
    zip_path = repo_dir / rel_zip_posix
    manifest_path = releases_dir / "versions.json"
    notes_path = releases_dir / f"notes-{version_tag}.md"

    update_versions_manifest(
        manifest_path,
        version_tag=version_tag,
        message=args.message,
        details=args.details,
        rel_zip_path=rel_zip_posix,
    )

    subprocess.run(["git", "-C", str(repo_dir), "add", "-A"], check=True)
    _reset_sensitive_staged(repo_dir)
    staged_out = subprocess.run(
        ["git", "-C", str(repo_dir), "diff", "--cached", "--name-status"],
        capture_output=True,
        text=True,
    )
    staged_lines = [line.strip() for line in staged_out.stdout.splitlines() if line.strip()]

    log_range = f"{prev_tag}..HEAD" if prev_tag else "-n5"
    log_cmd = (
        ["git", "-C", str(repo_dir), "log", f"{prev_tag}..HEAD", "--oneline"]
        if prev_tag
        else ["git", "-C", str(repo_dir), "log", "-n", "5", "--oneline"]
    )
    log_out = subprocess.run(log_cmd, capture_output=True, text=True)
    commit_lines = [line.strip() for line in log_out.stdout.splitlines() if line.strip()]

    if args.notes_file and Path(args.notes_file).is_file():
        write_utf8_no_bom(notes_path, Path(args.notes_file).read_text(encoding="utf-8-sig"))
    else:
        write_release_notes(
            notes_path,
            version_tag=version_tag,
            message=args.message,
            details=args.details,
            prev_tag=prev_tag,
            commit_lines=commit_lines,
            staged_lines=staged_lines,
        )

    subprocess.run(["git", "-C", str(repo_dir), "add", "-A"], check=True)
    _reset_sensitive_staged(repo_dir)

    staged_names = subprocess.run(
        ["git", "-C", str(repo_dir), "diff", "--cached", "--name-only"],
        capture_output=True,
        text=True,
    )
    if staged_names.stdout.strip():
        commit_msg = (
            f"{args.message.strip()}\n\n{sanitize_release_text(args.details).strip()}"
            if args.details.strip()
            else args.message.strip()
        )
        subprocess.run(["git", "-C", str(repo_dir), "commit", "-m", commit_msg], check=True)
        print(f"COMMITTED: {args.message.strip()}")
    else:
        print("NO_NEW_CHANGES_TO_COMMIT")

    _, file_count, _ = build_source_zip(repo_dir, version_tag, zip_path)
    sha_proc = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    subprocess.run(["git", "-C", str(repo_dir), "tag", version_tag], check=True)
    print(f"LOCAL_TAG={version_tag} COMMIT={sha_proc.stdout.strip()} ZIP={rel_zip_posix} FILES={file_count}")

    assets: list[Path] = [zip_path]
    release_app_dir = repo_dir / "release-app"
    if release_app_dir.is_dir():
        setup_exes = sorted(
            release_app_dir.glob("Soony-Setup-*.exe"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if setup_exes:
            assets.append(setup_exes[0])
            print(f"SETUP_INSTALLER={setup_exes[0].as_posix()}")

        unpacked_dir = release_app_dir / "win-unpacked"
        if args.include_packaged_zip and (unpacked_dir / "Soony.exe").is_file():
            exe_zip = releases_dir / f"soony-win-{version_tag}.zip"
            build_packaged_zip(unpacked_dir, version_tag, exe_zip)
            assets.append(exe_zip)
            print(f"PACKAGED_ZIP={exe_zip.as_posix()}")

    if args.skip_github:
        return 0

    notes_body = notes_path.read_text(encoding="utf-8")
    return upload_github_release(
        repo_dir=repo_dir,
        repo_name=args.repo_name,
        tag=version_tag,
        notes_body=notes_body,
        assets=assets,
        private=args.private,
        push_git=True,
    )


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Soony canonical cumulative release tool")
    ap.add_argument("--repo-dir", default=str(default_repo_dir()))
    ap.add_argument("--repo-name", default="soony")
    ap.add_argument("--version", default="")
    ap.add_argument("-m", "--message", default="chore(soony): incremental update and release")
    ap.add_argument("--details", default="")
    ap.add_argument("--notes-file", default="")
    ap.add_argument("--include-packaged-zip", action="store_true")
    ap.add_argument("--private", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="Build and verify zip in memory/target path without committing or pushing")
    ap.add_argument("--zip-only", action="store_true", help="Only generate the source zip")
    ap.add_argument("--zip-out", default="", help="Optional output path for --dry-run / --zip-only")
    ap.add_argument("--skip-github", action="store_true", help="Create local commit, tag, notes, and zip without pushing")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    return run_release(args)


if __name__ == "__main__":
    raise SystemExit(main())
