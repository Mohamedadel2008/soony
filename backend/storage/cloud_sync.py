"""Unified multi-instance central online database sync manager for Soony."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from config import SettingsManager, SoonySettings
from storage.db import (
    SoonyDB,
    _NEW_COHORT_SET,
    is_valid_cohort_license_code,
)


_INSTANCE_LOCK: CloudSyncManager | None = None


def _sql_lit(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val).replace("'", "''")
    return f"'{s}'"


def _find_psql_exe() -> str | None:
    found = shutil.which("psql")
    if found:
        return found
    for cand in (
        r"C:\Program Files\PostgreSQL\18\bin\psql.exe",
        r"C:\Program Files\PostgreSQL\17\bin\psql.exe",
        r"C:\Program Files\PostgreSQL\16\bin\psql.exe",
    ):
        if Path(cand).exists():
            return cand
    return None


class CloudSyncManager:
    """Flushes local sync_outbox events to a unified online database & merges cross-instance knowledge."""

    def __init__(self, db: SoonyDB | None = None, settings: SoonySettings | None = None) -> None:
        self.db = db
        self._explicit_settings = settings
        self._sync_lock = asyncio.Lock()
        self._last_result: dict[str, Any] = {}

    def _cfg(self) -> SoonySettings:
        if self._explicit_settings is not None:
            return self._explicit_settings
        return SettingsManager().current

    def _detect_provider(self, cfg: SoonySettings) -> str:
        raw_prov = (getattr(cfg, "cloud_db_provider", "auto") or "auto").strip().lower()
        url = (getattr(cfg, "cloud_db_url", "") or "").strip()
        repo = (getattr(cfg, "cloud_sync_repo", "") or "").strip()
        gh_tok = (getattr(cfg, "github_token", "") or "").strip()

        if raw_prov != "auto" and raw_prov in {"supabase", "postgres", "http", "github", "local_only"}:
            if raw_prov == "local_only":
                return "local_only"
            return raw_prov

        low = url.lower()
        if "supabase.co" in low or "/rest/v1" in low:
            return "supabase"
        if low.startswith(("postgres://", "postgresql://")):
            return "postgres"
        if low.startswith(("http://", "https://")):
            return "http"
        if repo and gh_tok:
            return "github"
        return "unconfigured"

    def is_configured(self, cfg: SoonySettings | None = None) -> bool:
        c = cfg or self._cfg()
        prov = self._detect_provider(c)
        if prov in {"unconfigured", "local_only"}:
            return False
        if prov == "github":
            return bool((getattr(c, "cloud_sync_repo", "") or "").strip() and (getattr(c, "github_token", "") or "").strip())
        if prov == "supabase":
            return bool((getattr(c, "cloud_db_url", "") or "").strip() and (getattr(c, "cloud_db_key", "") or "").strip())
        return bool((getattr(c, "cloud_db_url", "") or "").strip())

    def status(self) -> dict[str, Any]:
        cfg = self._cfg()
        prov = self._detect_provider(cfg)
        configured = self.is_configured(cfg)
        stats = self.db.get_sync_stats() if self.db else {
            "device_id": "unknown",
            "pending_count": 0,
            "synced_count": 0,
            "last_synced_at": "",
        }
        schema_path = str((Path(__file__).resolve().parent / "soony_central_schema.sql"))
        url_preview = ""
        raw_url = (getattr(cfg, "cloud_db_url", "") or "").strip()
        if raw_url:
            url_preview = raw_url.split("@")[-1][:80]
        return {
            "configured": configured,
            "provider": prov,
            "status": "ready" if configured else "queued_locally_needs_online_config",
            "device_id": stats.get("device_id", ""),
            "pending": stats.get("pending_count", 0),
            "pending_count": stats.get("pending_count", 0),
            "synced_count": stats.get("synced_count", 0),
            "last_synced_at": stats.get("last_synced_at", ""),
            "url_preview": url_preview,
            "cloud_sync_repo": getattr(cfg, "cloud_sync_repo", ""),
            "schema_path": schema_path,
            "psql_available": bool(_find_psql_exe()),
            "last_result": self._last_result,
        }

    async def sync_pending(self, *, limit: int = 100) -> dict[str, Any]:
        if self.db is None:
            return {"ok": False, "configured": False, "status": "no_local_db"}

        async with self._sync_lock:
            cfg = self._cfg()
            prov = self._detect_provider(cfg)
            stats_before = self.db.get_sync_stats()
            if not self.is_configured(cfg):
                res = {
                    "ok": False,
                    "configured": False,
                    "provider": prov,
                    "status": "queued_locally_needs_online_config",
                    "pushed": 0,
                    "pulled": 0,
                    "pending_count": stats_before.get("pending_count", 0),
                    "message": "كل البيانات محفوظة في طابور المزامنة المحلي، وأضف رابط قاعدة البيانات السحابية (Supabase / PostgreSQL / HTTPS أو GitHub Sync Repo) للربط الفوري عبر كل النسخ.",
                }
                self._last_result = res
                return res

            self.db.ensure_license_codes_seeded()
            pending = self.db.list_pending_sync(limit=limit)
            snapshot = self.db.export_sync_snapshot(limit=80)
            try:
                if prov == "supabase":
                    res = await self._sync_supabase(cfg, pending, snapshot)
                elif prov == "postgres":
                    res = await asyncio.to_thread(self._sync_postgres_sync, cfg, pending, snapshot)
                elif prov == "http":
                    res = await self._sync_http(cfg, pending, snapshot)
                elif prov == "github":
                    res = await self._sync_github(cfg, pending, snapshot)
                else:
                    res = {
                        "ok": False,
                        "configured": False,
                        "provider": prov,
                        "status": "queued_locally_needs_online_config",
                        "pushed": 0,
                        "pulled": 0,
                    }
            except Exception as exc:
                for ev in pending[:20]:
                    self.db.mark_sync_error(ev["id"], str(exc))
                res = {
                    "ok": False,
                    "configured": True,
                    "provider": prov,
                    "status": "sync_error",
                    "error": str(exc),
                    "pushed": 0,
                    "pulled": 0,
                    "pending_count": len(pending),
                }

            self._last_result = res
            return res

    async def _sync_supabase(
        self, cfg: SoonySettings, pending: list[dict[str, Any]], snapshot: dict[str, Any]
    ) -> dict[str, Any]:
        assert self.db is not None
        base = cfg.cloud_db_url.strip().rstrip("/")
        if not base.endswith("/rest/v1"):
            rest_base = f"{base}/rest/v1"
        else:
            rest_base = base
        key = cfg.cloud_db_key.strip()
        headers = {
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=minimal",
        }
        dev_id = self.db.get_device_id()
        now = datetime.now(timezone.utc).isoformat()
        pushed = 0
        pulled = 0

        async with httpx.AsyncClient(timeout=18.0, trust_env=False) as hc:
            # 1. Upsert instance heartbeat
            inst_r = await hc.post(
                f"{rest_base}/soony_instances",
                headers=headers,
                json={
                    "device_id": dev_id,
                    "user_name": cfg.user_name,
                    "last_seen_at": now,
                },
            )
            if inst_r.status_code >= 400:
                raise RuntimeError(f"Supabase instances HTTP {inst_r.status_code}: {inst_r.text[:160]}")

            # 2. Push normalized sync_events batch + typed shared directives/repos/skills
            if pending:
                event_rows = [
                    {
                        "id": ev["id"],
                        "device_id": ev["device_id"],
                        "entity_type": ev["entity_type"],
                        "entity_id": ev["entity_id"],
                        "operation": ev.get("operation", "upsert"),
                        "payload": ev.get("payload") or {},
                        "created_at": ev.get("created_at") or now,
                    }
                    for ev in pending
                ]
                ev_r = await hc.post(f"{rest_base}/soony_sync_events", headers=headers, json=event_rows)
                if ev_r.status_code >= 400:
                    raise RuntimeError(f"Supabase sync_events HTTP {ev_r.status_code}: {ev_r.text[:160]}")
                self.db.mark_sync_done([ev["id"] for ev in pending])
                pushed = len(pending)

            for sd in (snapshot.get("self_directives") or [])[:25]:
                await hc.post(
                    f"{rest_base}/soony_self_directives",
                    headers=headers,
                    json={
                        "id": sd["id"],
                        "device_id": sd.get("device_id") or dev_id,
                        "title": sd.get("title", ""),
                        "directive": sd.get("directive") or sd.get("directive_text") or "",
                        "category": sd.get("category", "general"),
                        "source_repo": sd.get("source_repo", ""),
                        "priority": float(sd.get("priority") or 1.0),
                        "enabled": bool(sd.get("enabled", True)),
                        "updated_at": sd.get("updated_at") or now,
                    },
                )

            # 2a. Purge legacy/revoked license codes from central Supabase table when cohort migration is pending
            if self.db.is_license_cloud_purge_pending():
                keep_csv = ",".join(sorted(_NEW_COHORT_SET))
                try:
                    if hasattr(hc, "delete"):
                        del_r = await hc.delete(
                            f"{rest_base}/soony_license_codes?code=not.in.({keep_csv})",
                            headers={"apikey": key, "Authorization": f"Bearer {key}"},
                        )
                        if del_r.status_code < 400:
                            self.db.clear_license_cloud_purge_pending()
                except Exception:
                    pass

            # 2b. Push typed license_codes (bound on this device) and license_violations to central license tables
            lic_upserts: dict[str, dict[str, Any]] = {}
            for lc in snapshot.get("license_codes") or []:
                if (
                    isinstance(lc, dict)
                    and str(lc.get("status") or "unused") != "unused"
                    and str(lc.get("bound_device_id") or "") in {"", dev_id}
                ):
                    c = re.sub(r"[^A-Z0-9]", "", str(lc.get("code") or "").strip().upper())
                    if c and is_valid_cohort_license_code(c):
                        lic_upserts[c] = {
                            "code": c,
                            "batch_index": int(lc.get("batch_index") or 0),
                            "tier": "cloud_online",
                            "code_hash": str(lc.get("code_hash") or ""),
                            "status": str(lc.get("status") or "bound"),
                            "bound_ip": str(lc.get("bound_ip") or ""),
                            "bound_device_id": str(lc.get("bound_device_id") or ""),
                            "failed_attempts": int(lc.get("failed_attempts") or 0),
                            "last_failed_ip": str(lc.get("last_failed_ip") or ""),
                            "activated_at": str(lc.get("activated_at") or ""),
                            "locked_at": str(lc.get("locked_at") or ""),
                            "updated_at": str(lc.get("updated_at") or now),
                        }
            viol_rows: list[dict[str, Any]] = []
            for ev in pending:
                pl = ev.get("payload") or {}
                if ev.get("entity_type") == "license_code" and pl.get("code"):
                    c = re.sub(r"[^A-Z0-9]", "", str(pl["code"]).strip().upper())
                    if not c or not is_valid_cohort_license_code(c):
                        continue
                    lic_upserts[c] = {
                        "code": c,
                        "batch_index": int(pl.get("batch_index") or 0),
                        "tier": "cloud_online",
                        "code_hash": str(pl.get("code_hash") or ""),
                        "status": str(pl.get("status") or "bound"),
                        "bound_ip": str(pl.get("bound_ip") or ""),
                        "bound_device_id": str(pl.get("bound_device_id") or dev_id),
                        "failed_attempts": int(pl.get("failed_attempts") or 0),
                        "last_failed_ip": str(pl.get("last_failed_ip") or ""),
                        "activated_at": str(pl.get("activated_at") or ""),
                        "locked_at": str(pl.get("locked_at") or ""),
                        "updated_at": str(pl.get("updated_at") or now),
                    }
                elif ev.get("entity_type") == "license_violation" and pl.get("code"):
                    vc = re.sub(r"[^A-Z0-9]", "", str(pl["code"]).strip().upper())
                    if not vc or not is_valid_cohort_license_code(vc):
                        continue
                    viol_rows.append(
                        {
                            "id": str(pl.get("id") or ev["entity_id"]),
                            "code": vc,
                            "expected_ip": str(pl.get("expected_ip") or ""),
                            "attempted_ip": str(pl.get("attempted_ip") or ""),
                            "device_id": str(pl.get("device_id") or dev_id),
                            "attempt_number": int(pl.get("attempt_number") or 1),
                            "status": str(pl.get("status") or "warning"),
                            "created_at": str(pl.get("created_at") or now),
                        }
                    )
            if lic_upserts:
                await hc.post(f"{rest_base}/soony_license_codes", headers=headers, json=list(lic_upserts.values()))
            if viol_rows:
                await hc.post(f"{rest_base}/soony_license_violations", headers=headers, json=viol_rows)

            # 3. Pull cross-instance directives, learned repos & bound license codes from other Soony devices
            pull_dirs = await hc.get(
                f"{rest_base}/soony_self_directives?select=*&enabled=eq.true&order=priority.desc&limit=40",
                headers={"apikey": key, "Authorization": f"Bearer {key}"},
            )
            pull_repos = await hc.get(
                f"{rest_base}/soony_learned_repos?select=*&order=last_studied_at.desc&limit=40",
                headers={"apikey": key, "Authorization": f"Bearer {key}"},
            )
            pull_licenses = await hc.get(
                f"{rest_base}/soony_license_codes?select=*&status=neq.unused&limit=500",
                headers={"apikey": key, "Authorization": f"Bearer {key}"},
            )
            raw_pulled_licenses = pull_licenses.json() if pull_licenses.status_code == 200 else []
            valid_pulled_licenses = [
                row
                for row in (raw_pulled_licenses if isinstance(raw_pulled_licenses, list) else [])
                if isinstance(row, dict) and is_valid_cohort_license_code(str(row.get("code") or ""))
            ]
            merged = self.db.apply_remote_snapshot(
                {
                    "device_id": "remote-supabase",
                    "self_directives": pull_dirs.json() if pull_dirs.status_code == 200 else [],
                    "learned_repos": pull_repos.json() if pull_repos.status_code == 200 else [],
                    "license_codes": valid_pulled_licenses,
                }
            )
            pulled = int(merged.get("applied", 0))

        return {
            "ok": True,
            "configured": True,
            "provider": "supabase",
            "status": "synced",
            "pushed": pushed,
            "pulled": pulled,
            "pending_count": self.db.get_sync_stats().get("pending_count", 0),
        }

    def _sync_postgres_sync(
        self, cfg: SoonySettings, pending: list[dict[str, Any]], snapshot: dict[str, Any]
    ) -> dict[str, Any]:
        assert self.db is not None
        dsn = cfg.cloud_db_url.strip()
        psql = _find_psql_exe()
        if not psql:
            raise RuntimeError("PostgreSQL client `psql` غير مثبت ولا توجد مكتبة `psycopg`.")

        schema_file = Path(__file__).resolve().parent / "soony_central_schema.sql"
        dev_id = self.db.get_device_id()
        now = datetime.now(timezone.utc).isoformat()
        purge_pg = self.db.is_license_cloud_purge_pending()
        stmts: list[str] = [
            f"INSERT INTO soony_instances (device_id, user_name, last_seen_at) VALUES ({_sql_lit(dev_id)}, {_sql_lit(cfg.user_name)}, {_sql_lit(now)}) ON CONFLICT (device_id) DO UPDATE SET user_name = EXCLUDED.user_name, last_seen_at = EXCLUDED.last_seen_at;"
        ]
        if purge_pg:
            cohort_lits = ", ".join(_sql_lit(c) for c in sorted(_NEW_COHORT_SET))
            stmts.append(f"DELETE FROM soony_license_codes WHERE code NOT IN ({cohort_lits});")
        for ev in pending:
            p_json = json.dumps(ev.get("payload") or {}, ensure_ascii=False)
            stmts.append(
                "INSERT INTO soony_sync_events (id, device_id, entity_type, entity_id, operation, payload, created_at) "
                f"VALUES ({_sql_lit(ev['id'])}, {_sql_lit(ev['device_id'])}, {_sql_lit(ev['entity_type'])}, "
                f"{_sql_lit(ev['entity_id'])}, {_sql_lit(ev.get('operation', 'upsert'))}, {_sql_lit(p_json)}::jsonb, {_sql_lit(ev.get('created_at') or now)}) "
                "ON CONFLICT (id) DO NOTHING;"
            )
            pl = ev.get("payload") or {}
            if ev.get("entity_type") == "license_code" and pl.get("code"):
                lc_code = re.sub(r"[^A-Z0-9]", "", str(pl["code"]).strip().upper())
                if not is_valid_cohort_license_code(lc_code):
                    continue
                stmts.append(
                    "INSERT INTO soony_license_codes (code, batch_index, tier, code_hash, status, bound_ip, bound_device_id, failed_attempts, last_failed_ip, activated_at, locked_at, updated_at) "
                    f"VALUES ({_sql_lit(lc_code)}, {int(pl.get('batch_index') or 0)}, 'cloud_online', {_sql_lit(pl.get('code_hash') or '')}, {_sql_lit(pl.get('status') or 'bound')}, "
                    f"{_sql_lit(pl.get('bound_ip') or '')}, {_sql_lit(pl.get('bound_device_id') or dev_id)}, {int(pl.get('failed_attempts') or 0)}, "
                    f"{_sql_lit(pl.get('last_failed_ip') or '')}, {_sql_lit(pl.get('activated_at') or '')}, {_sql_lit(pl.get('locked_at') or '')}, {_sql_lit(pl.get('updated_at') or now)}) "
                    "ON CONFLICT (code) DO UPDATE SET tier = 'cloud_online', code_hash = COALESCE(NULLIF(EXCLUDED.code_hash, ''), soony_license_codes.code_hash), status = EXCLUDED.status, bound_ip = EXCLUDED.bound_ip, bound_device_id = EXCLUDED.bound_device_id, failed_attempts = GREATEST(soony_license_codes.failed_attempts, EXCLUDED.failed_attempts), last_failed_ip = EXCLUDED.last_failed_ip, locked_at = EXCLUDED.locked_at, updated_at = EXCLUDED.updated_at;"
                )
            elif ev.get("entity_type") == "license_violation" and pl.get("code"):
                vc_code = re.sub(r"[^A-Z0-9]", "", str(pl["code"]).strip().upper())
                if not is_valid_cohort_license_code(vc_code):
                    continue
                stmts.append(
                    "INSERT INTO soony_license_violations (id, code, expected_ip, attempted_ip, device_id, attempt_number, status, created_at) "
                    f"VALUES ({_sql_lit(pl.get('id') or ev['entity_id'])}, {_sql_lit(vc_code)}, {_sql_lit(pl.get('expected_ip') or '')}, "
                    f"{_sql_lit(pl.get('attempted_ip') or '')}, {_sql_lit(pl.get('device_id') or dev_id)}, {int(pl.get('attempt_number') or 1)}, "
                    f"{_sql_lit(pl.get('status') or 'warning')}, {_sql_lit(pl.get('created_at') or now)}) "
                    "ON CONFLICT (id) DO NOTHING;"
                )
        sql_script = "\n".join(stmts)
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

        if schema_file.exists():
            init_proc = subprocess.run(
                [psql, dsn, "-v", "ON_ERROR_STOP=1", "-f", str(schema_file)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20.0,
                creationflags=creationflags,
            )
            if init_proc.returncode != 0:
                raise RuntimeError(f"PostgreSQL schema init error: {init_proc.stderr[:220]}")

        proc = subprocess.run(
            [psql, dsn, "-v", "ON_ERROR_STOP=1", "-c", sql_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20.0,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"PostgreSQL sync error: {proc.stderr[:220]}")

        self.db.mark_sync_done([ev["id"] for ev in pending])
        if purge_pg:
            self.db.clear_license_cloud_purge_pending()
        return {
            "ok": True,
            "configured": True,
            "provider": "postgres",
            "status": "synced",
            "pushed": len(pending),
            "pulled": 0,
            "pending_count": self.db.get_sync_stats().get("pending_count", 0),
        }

    async def _sync_http(
        self, cfg: SoonySettings, pending: list[dict[str, Any]], snapshot: dict[str, Any]
    ) -> dict[str, Any]:
        assert self.db is not None
        base = cfg.cloud_db_url.strip().rstrip("/")
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if cfg.cloud_db_key.strip():
            headers["Authorization"] = f"Bearer {cfg.cloud_db_key.strip()}"
        async with httpx.AsyncClient(timeout=18.0, trust_env=False) as hc:
            push_url = base if base.endswith("/sync/push") else f"{base}/sync/push"
            pr = await hc.post(
                push_url,
                headers=headers,
                json={"device_id": self.db.get_device_id(), "events": pending, "snapshot": snapshot},
            )
            if pr.status_code >= 400:
                raise RuntimeError(f"HTTP hub sync failed ({pr.status_code}): {pr.text[:160]}")
            if pending:
                self.db.mark_sync_done([ev["id"] for ev in pending])
            pulled = 0
            try:
                pull_base = base[:-10] if base.endswith("/sync/push") else base
                gr = await hc.get(
                    f"{pull_base}/sync/pull",
                    params={"device_id": self.db.get_device_id()},
                    headers=headers,
                )
                if gr.status_code == 200:
                    data = gr.json() or {}
                    pulled = int(self.db.apply_remote_snapshot(data).get("applied", 0))
            except Exception:
                pass
        return {
            "ok": True,
            "configured": True,
            "provider": "http",
            "status": "synced",
            "pushed": len(pending),
            "pulled": pulled,
            "pending_count": self.db.get_sync_stats().get("pending_count", 0),
        }

    async def _sync_github(
        self, cfg: SoonySettings, pending: list[dict[str, Any]], snapshot: dict[str, Any]
    ) -> dict[str, Any]:
        assert self.db is not None
        repo = (cfg.cloud_sync_repo or "").strip().strip("/")
        token = (cfg.github_token or "").strip()
        dev_id = self.db.get_device_id()
        path = f"instances/{dev_id}/snapshot.json"
        api_url = f"https://api.github.com/repos/{repo}/contents/{path}"
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(timeout=18.0, trust_env=False) as hc:
            sha = None
            get_r = await hc.get(api_url, headers=headers)
            if get_r.status_code == 200:
                sha = (get_r.json() or {}).get("sha")
            content_b64 = base64.b64encode(
                json.dumps(
                    {"snapshot": snapshot, "recent_events": [e.get("payload") for e in pending[:40]]},
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8")
            ).decode("ascii")
            body: dict[str, Any] = {
                "message": f"sync(soony): {dev_id} ({len(pending)} events)",
                "content": content_b64,
            }
            if sha:
                body["sha"] = sha
            put_r = await hc.put(api_url, headers=headers, json=body)
            if put_r.status_code >= 400:
                raise RuntimeError(f"GitHub sync HTTP {put_r.status_code}: {put_r.text[:160]}")
            if pending:
                self.db.mark_sync_done([ev["id"] for ev in pending])
        return {
            "ok": True,
            "configured": True,
            "provider": "github",
            "status": "synced",
            "pushed": len(pending),
            "pulled": 0,
            "pending_count": self.db.get_sync_stats().get("pending_count", 0),
        }

    sync_now = sync_pending
    flush = sync_pending


def remote_license_binding_lookup(code: str, settings: SoonySettings | None = None) -> dict[str, Any] | None:
    """Online check of a cloud_online code's binding (code_hash, bound_ip, device_id, activated_at).

    Returns the remote row, {} when the code has no remote binding or is outside the active
    100-code cohort, or None when the online DB is unconfigured/unreachable (caller then enforces
    deterministically via local SQLite).
    """
    try:
        norm_code = re.sub(r"[^A-Z0-9]", "", str(code or "").strip().upper())
        if not norm_code or not is_valid_cohort_license_code(norm_code):
            return {}
        cfg = settings or SettingsManager().current
        mgr = CloudSyncManager(None, cfg)
        prov = mgr._detect_provider(cfg)
        if not mgr.is_configured(cfg):
            return None
        if prov == "supabase":
            base = cfg.cloud_db_url.strip().rstrip("/")
            rest_base = base if base.endswith("/rest/v1") else f"{base}/rest/v1"
            key = cfg.cloud_db_key.strip()
            headers = {"apikey": key, "Authorization": f"Bearer {key}"}
            r = httpx.get(
                f"{rest_base}/soony_license_codes",
                params={"select": "code,batch_index,bound_ip,bound_device_id,activated_at,status", "code": f"eq.{norm_code}", "limit": "1"},
                headers=headers,
                timeout=4.0,
                trust_env=False,
            )
            if r.status_code != 200:
                return None
            rows = r.json()
            if not rows:
                return {}
            row = rows[0]
            row_code = re.sub(r"[^A-Z0-9]", "", str(row.get("code") or norm_code).strip().upper())
            if not is_valid_cohort_license_code(row_code):
                return {}
            if str(row.get("status") or "unused").lower() == "unused" or not (
                str(row.get("bound_ip") or "").strip() or str(row.get("bound_device_id") or "").strip()
            ):
                return {}
            return dict(row)
        if prov == "http":
            base = cfg.cloud_db_url.strip().rstrip("/")
            pull_base = base[:-10] if base.endswith("/sync/push") else base
            headers: dict[str, str] = {}
            if cfg.cloud_db_key.strip():
                headers["Authorization"] = f"Bearer {cfg.cloud_db_key.strip()}"
            r = httpx.get(
                f"{pull_base}/license/binding",
                params={"code": norm_code},
                headers=headers,
                timeout=4.0,
                trust_env=False,
            )
            if r.status_code != 200:
                return None
            data = r.json()
            row = data.get("binding") if isinstance(data, dict) and "binding" in data else data
            if not isinstance(row, dict) or not row:
                return {}
            row_code = re.sub(r"[^A-Z0-9]", "", str(row.get("code") or norm_code).strip().upper())
            if not is_valid_cohort_license_code(row_code):
                return {}
            if str(row.get("status") or "unused").lower() == "unused" or not (
                str(row.get("bound_ip") or "").strip() or str(row.get("bound_device_id") or "").strip()
            ):
                return {}
            return dict(row)
        return None
    except Exception:
        return None


def remote_license_binding_push(binding: dict[str, Any], settings: SoonySettings | None = None) -> bool:
    """Best-effort immediate push of a cloud_online code activation binding to the remote CloudSync DB."""
    try:
        cfg = settings or SettingsManager().current
        mgr = CloudSyncManager(None, cfg)
        prov = mgr._detect_provider(cfg)
        if not mgr.is_configured(cfg):
            return False
        code = re.sub(r"[^A-Z0-9]", "", str(binding.get("code") or "").strip().upper())
        if not code or not is_valid_cohort_license_code(code):
            return False
        now = datetime.now(timezone.utc).isoformat()
        dev_id = str(binding.get("bound_device_id") or binding.get("device_id") or "")
        row = {
            "code": code,
            "batch_index": int(binding.get("batch_index") or 0),
            "tier": "cloud_online",
            "code_hash": str(binding.get("code_hash") or ""),
            "status": str(binding.get("status") or "bound"),
            "bound_ip": str(binding.get("bound_ip") or ""),
            "bound_device_id": dev_id,
            "failed_attempts": int(binding.get("failed_attempts") or 0),
            "last_failed_ip": str(binding.get("last_failed_ip") or ""),
            "activated_at": str(binding.get("activated_at") or now),
            "locked_at": str(binding.get("locked_at") or ""),
            "updated_at": str(binding.get("updated_at") or now),
        }
        if prov == "supabase":
            base = cfg.cloud_db_url.strip().rstrip("/")
            rest_base = base if base.endswith("/rest/v1") else f"{base}/rest/v1"
            key = cfg.cloud_db_key.strip()
            headers = {
                "apikey": key,
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Prefer": "resolution=merge-duplicates,return=minimal",
            }
            r = httpx.post(
                f"{rest_base}/soony_license_codes",
                headers=headers,
                json=[row],
                timeout=4.0,
                trust_env=False,
            )
            return r.status_code < 400
        if prov == "http":
            base = cfg.cloud_db_url.strip().rstrip("/")
            push_url = base if base.endswith("/sync/push") else f"{base}/sync/push"
            headers_http: dict[str, str] = {"Content-Type": "application/json"}
            if cfg.cloud_db_key.strip():
                headers_http["Authorization"] = f"Bearer {cfg.cloud_db_key.strip()}"
            r = httpx.post(
                push_url,
                headers=headers_http,
                json={
                    "device_id": dev_id,
                    "events": [
                        {
                            "entity_type": "license_code",
                            "entity_id": code,
                            "operation": "upsert",
                            "payload": binding,
                            "created_at": now,
                        }
                    ],
                    "snapshot": {"license_codes": [row]},
                },
                timeout=4.0,
                trust_env=False,
            )
            return r.status_code < 400
        return False
    except Exception:
        return False


def get_cloud_sync(db: SoonyDB | None = None, settings: SoonySettings | None = None) -> CloudSyncManager:
    global _INSTANCE_LOCK
    if _INSTANCE_LOCK is None:
        _INSTANCE_LOCK = CloudSyncManager(db=db, settings=settings)
    else:
        if db is not None and _INSTANCE_LOCK.db is None:
            _INSTANCE_LOCK.db = db
        if settings is not None:
            _INSTANCE_LOCK._explicit_settings = settings
    return _INSTANCE_LOCK
