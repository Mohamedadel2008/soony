from __future__ import annotations

import hashlib
import hmac
import json
import math
import platform
import re
import socket
import sqlite3
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


_LICENSE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_LICENSE_SALT = b"soony-v1.4.18-license-cohort-v2-clean"
LICENSE_COHORT_VERSION = "v2-1.4.18"
LICENSE_STANDARD_CODES = 50
LICENSE_ONLINE_CODES = 50
LICENSE_TOTAL_CODES = 100
_ADMIN_CODE_SALT = b"soony-admin-session-v2:"
_ADMIN_CODE_DIGEST = "448ebc00379379b3c1e24e4d9e032c070c007aa5be20e85135a495ca79816e43"
ADMIN_IDLE_TIMEOUT_SEC = 3600
_LICENSE_LOCK_MSG = "تم قفل وإيقاف تطبيق سوني نهائياً على هذا الجهاز نظراً لمخالفة شروط الاستخدام ومحاولة تفعيل كود مربوط بجهاز آخر. للتواصل: @mo7amed3dl"
_LICENSE_MSG_1 = "الكود ده مربوط بـ IP تاني حالياً ومينفعش يشتغل على أكتر من جهاز."
_LICENSE_MSG_2 = "لو أنت مختبر مصرح بيه من باشمهندس محمد عادل تقدر تبعت ليه سكرين شوت للشاشة وهو يتصرف معاك، وده حسابه على الواتساب: @mo7amed3dl"


def _generate_cohort_codes(count: int = LICENSE_TOTAL_CODES) -> list[str]:
    """Deterministically generate the active cohort of unique 8-char license codes."""
    target = max(LICENSE_TOTAL_CODES, min(100, int(count)))
    codes: list[str] = []
    seen: set[str] = set()
    for idx in range(1, target + 1):
        nonce = 0
        while True:
            digest = hmac.new(
                _LICENSE_SALT,
                f"soony-batch-{idx}-{nonce}".encode("utf-8"),
                hashlib.sha256,
            ).digest()
            cand = "".join(_LICENSE_ALPHABET[b % len(_LICENSE_ALPHABET)] for b in digest[:8])
            if cand not in seen:
                break
            nonce += 1
        seen.add(cand)
        codes.append(cand)
    return codes


_NEW_COHORT_CODES: tuple[str, ...] = tuple(_generate_cohort_codes(LICENSE_TOTAL_CODES))
_NEW_COHORT_SET: frozenset[str] = frozenset(_NEW_COHORT_CODES)


def is_valid_cohort_license_code(code: str) -> bool:
    """Return True iff normalized code belongs to the active v2 100-code cohort."""
    norm = re.sub(r"[^A-Z0-9]", "", (code or "").strip().upper())
    return norm in _NEW_COHORT_SET


def is_admin_license_code(code: str) -> bool:
    """Constant-time salted SHA-256 verification of the master admin code."""
    candidate = (code or "").strip() if isinstance(code, str) else str(code or "").strip()
    if not candidate:
        return False
    digest = hashlib.sha256(_ADMIN_CODE_SALT + candidate.encode("utf-8")).hexdigest()
    return hmac.compare_digest(digest, _ADMIN_CODE_DIGEST)


def license_code_hash(code: str) -> str:
    """Deterministic SHA-256 hash of a normalized license code for cloud verification."""
    norm = re.sub(r"[^A-Z0-9]", "", (code or "").strip().upper())
    return hashlib.sha256(f"soony-lic:{norm}".encode("utf-8")).hexdigest()


def get_device_fingerprint() -> str:
    """Stable machine fingerprint derived from OS hostname, MAC node, and Windows MachineGuid."""
    parts = [platform.node() or "", str(uuid.getnode())]
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
            ) as k:
                guid, _ = winreg.QueryValueEx(k, "MachineGuid")
                if guid:
                    parts.append(str(guid))
        except Exception:
            pass
    raw = "|".join(parts).encode("utf-8", errors="ignore")
    return hashlib.sha256(raw).hexdigest()[:24]


def get_local_primary_ip() -> str:
    """Best-effort detection of the primary outbound IPv4 address of this machine."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(0.25)
            sock.connect(("8.8.8.8", 80))
            ip = str(sock.getsockname()[0] or "").strip()
            if ip and not ip.startswith("127."):
                return ip
        finally:
            sock.close()
    except Exception:
        pass
    try:
        import psutil

        for _iface, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if a.family == socket.AF_INET and a.address and not str(a.address).startswith("127."):
                    return str(a.address)
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return str(ip)
    except Exception:
        pass
    return "127.0.0.1"


class SoonyDB:
    """Lightweight local SQLite store for chats, memories, tasks, reminders, outputs, routines, and local activity."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._fts5_enabled = False
        self._device_id = ""
        self._init_schema()
        self._seed_default_routines()
        self._seed_default_workflows()

    def _ensure_columns(self, table: str, columns: dict[str, str]) -> None:
        existing = {
            row["name"]
            for row in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for col, col_def in columns.items():
            if col not in existing:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")

    def _configure_pragmas(self) -> None:
        for stmt in (
            "PRAGMA journal_mode=WAL;",
            "PRAGMA synchronous=NORMAL;",
            "PRAGMA busy_timeout=5000;",
            "PRAGMA foreign_keys=ON;",
            "PRAGMA temp_store=MEMORY;",
            "PRAGMA cache_size=-32000;",
            "PRAGMA mmap_size=67108864;",
        ):
            try:
                self._conn.execute(stmt)
            except sqlite3.Error:
                pass

    def _init_fts5(self) -> None:
        try:
            self._conn.executescript(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS fts_messages USING fts5(
                    item_id UNINDEXED,
                    session_id UNINDEXED,
                    role UNINDEXED,
                    content
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS fts_memories USING fts5(
                    item_id UNINDEXED,
                    tier UNINDEXED,
                    category UNINDEXED,
                    content,
                    app_context
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS fts_apps USING fts5(
                    item_id UNINDEXED,
                    name,
                    category,
                    aliases,
                    capabilities,
                    exe_path
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS fts_skills USING fts5(
                    item_id UNINDEXED,
                    name,
                    description,
                    triggers,
                    kind
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS fts_knowledge USING fts5(
                    item_id UNINDEXED,
                    name,
                    entity_type,
                    aliases,
                    summary
                );

                CREATE TRIGGER IF NOT EXISTS trg_messages_ai AFTER INSERT ON messages BEGIN
                    INSERT INTO fts_messages(item_id, session_id, role, content)
                    VALUES (NEW.id, NEW.session_id, NEW.role, NEW.content);
                END;
                CREATE TRIGGER IF NOT EXISTS trg_messages_au AFTER UPDATE ON messages BEGIN
                    DELETE FROM fts_messages WHERE item_id = OLD.id;
                    INSERT INTO fts_messages(item_id, session_id, role, content)
                    VALUES (NEW.id, NEW.session_id, NEW.role, NEW.content);
                END;
                CREATE TRIGGER IF NOT EXISTS trg_messages_ad AFTER DELETE ON messages BEGIN
                    DELETE FROM fts_messages WHERE item_id = OLD.id;
                END;

                CREATE TRIGGER IF NOT EXISTS trg_memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO fts_memories(item_id, tier, category, content, app_context)
                    VALUES (NEW.id, NEW.tier, NEW.category, NEW.content, COALESCE(NEW.app_context, ''));
                END;
                CREATE TRIGGER IF NOT EXISTS trg_memories_au AFTER UPDATE ON memories BEGIN
                    DELETE FROM fts_memories WHERE item_id = OLD.id;
                    INSERT INTO fts_memories(item_id, tier, category, content, app_context)
                    VALUES (NEW.id, NEW.tier, NEW.category, NEW.content, COALESCE(NEW.app_context, ''));
                END;
                CREATE TRIGGER IF NOT EXISTS trg_memories_ad AFTER DELETE ON memories BEGIN
                    DELETE FROM fts_memories WHERE item_id = OLD.id;
                END;

                CREATE TRIGGER IF NOT EXISTS trg_apps_ai AFTER INSERT ON installed_apps BEGIN
                    INSERT INTO fts_apps(item_id, name, category, aliases, capabilities, exe_path)
                    VALUES (NEW.app_id, NEW.name, NEW.category, NEW.aliases_json, NEW.capabilities_json, NEW.exe_path);
                END;
                CREATE TRIGGER IF NOT EXISTS trg_apps_au AFTER UPDATE ON installed_apps BEGIN
                    DELETE FROM fts_apps WHERE item_id = OLD.app_id;
                    INSERT INTO fts_apps(item_id, name, category, aliases, capabilities, exe_path)
                    VALUES (NEW.app_id, NEW.name, NEW.category, NEW.aliases_json, NEW.capabilities_json, NEW.exe_path);
                END;
                CREATE TRIGGER IF NOT EXISTS trg_apps_ad AFTER DELETE ON installed_apps BEGIN
                    DELETE FROM fts_apps WHERE item_id = OLD.app_id;
                END;

                CREATE TRIGGER IF NOT EXISTS trg_skills_ai AFTER INSERT ON learned_skills BEGIN
                    INSERT INTO fts_skills(item_id, name, description, triggers, kind)
                    VALUES (NEW.skill_id, NEW.name, NEW.description, NEW.trigger_patterns_json, NEW.kind);
                END;
                CREATE TRIGGER IF NOT EXISTS trg_skills_au AFTER UPDATE ON learned_skills BEGIN
                    DELETE FROM fts_skills WHERE item_id = OLD.skill_id;
                    INSERT INTO fts_skills(item_id, name, description, triggers, kind)
                    VALUES (NEW.skill_id, NEW.name, NEW.description, NEW.trigger_patterns_json, NEW.kind);
                END;
                CREATE TRIGGER IF NOT EXISTS trg_skills_ad AFTER DELETE ON learned_skills BEGIN
                    DELETE FROM fts_skills WHERE item_id = OLD.skill_id;
                END;

                CREATE TRIGGER IF NOT EXISTS trg_knowledge_ai AFTER INSERT ON knowledge_entities BEGIN
                    INSERT INTO fts_knowledge(item_id, name, entity_type, aliases, summary)
                    VALUES (NEW.id, NEW.name, NEW.entity_type, NEW.aliases_json, NEW.summary);
                END;
                CREATE TRIGGER IF NOT EXISTS trg_knowledge_au AFTER UPDATE ON knowledge_entities BEGIN
                    DELETE FROM fts_knowledge WHERE item_id = OLD.id;
                    INSERT INTO fts_knowledge(item_id, name, entity_type, aliases, summary)
                    VALUES (NEW.id, NEW.name, NEW.entity_type, NEW.aliases_json, NEW.summary);
                END;
                CREATE TRIGGER IF NOT EXISTS trg_knowledge_ad AFTER DELETE ON knowledge_entities BEGIN
                    DELETE FROM fts_knowledge WHERE item_id = OLD.id;
                END;
                """
            )
            self._fts5_enabled = True
        except sqlite3.Error:
            self._fts5_enabled = False
            return
        self._backfill_fts_indexes()

    def _backfill_fts_indexes(self) -> None:
        if not self._fts5_enabled:
            return
        mappings = (
            (
                "messages",
                "fts_messages",
                "INSERT INTO fts_messages(item_id, session_id, role, content) SELECT id, session_id, role, content FROM messages",
            ),
            (
                "memories",
                "fts_memories",
                "INSERT INTO fts_memories(item_id, tier, category, content, app_context) SELECT id, tier, category, content, COALESCE(app_context, '') FROM memories",
            ),
            (
                "installed_apps",
                "fts_apps",
                "INSERT INTO fts_apps(item_id, name, category, aliases, capabilities, exe_path) SELECT app_id, name, category, aliases_json, capabilities_json, exe_path FROM installed_apps",
            ),
            (
                "learned_skills",
                "fts_skills",
                "INSERT INTO fts_skills(item_id, name, description, triggers, kind) SELECT skill_id, name, description, trigger_patterns_json, kind FROM learned_skills",
            ),
            (
                "knowledge_entities",
                "fts_knowledge",
                "INSERT INTO fts_knowledge(item_id, name, entity_type, aliases, summary) SELECT id, name, entity_type, aliases_json, summary FROM knowledge_entities",
            ),
        )
        for src_tbl, fts_tbl, insert_sql in mappings:
            src_count = int(self._conn.execute(f"SELECT COUNT(*) FROM {src_tbl}").fetchone()[0])
            fts_count = int(self._conn.execute(f"SELECT COUNT(*) FROM {fts_tbl}").fetchone()[0])
            if src_count != fts_count:
                self._conn.execute(f"DELETE FROM {fts_tbl}")
                if src_count > 0:
                    self._conn.execute(insert_sql)

    def _init_schema(self) -> None:
        with self._lock:
            self._configure_pragmas()
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    provider TEXT DEFAULT '',
                    model_used TEXT DEFAULT '',
                    speed_tier TEXT DEFAULT '',
                    latency_ms REAL DEFAULT 0,
                    has_screen INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    tier TEXT DEFAULT 'core',
                    category TEXT DEFAULT 'general',
                    app_context TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    priority TEXT DEFAULT 'medium',
                    status TEXT DEFAULT 'todo',
                    deadline TEXT DEFAULT '',
                    subtasks_json TEXT DEFAULT '[]',
                    source TEXT DEFAULT 'manual',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reminders (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    status TEXT DEFAULT 'pending',
                    repeat_rule TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outputs (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    kind TEXT DEFAULT 'note',
                    content TEXT DEFAULT '',
                    file_path TEXT DEFAULT '',
                    folder_path TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS routines (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    icon TEXT DEFAULT 'sparkles',
                    apps_json TEXT DEFAULT '[]',
                    urls_json TEXT DEFAULT '[]',
                    gaming_mode INTEGER DEFAULT 0,
                    theme TEXT DEFAULT '',
                    system_hint TEXT DEFAULT '',
                    active_count INTEGER DEFAULT 0,
                    last_used_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS activity_logs (
                    id TEXT PRIMARY KEY,
                    process_name TEXT NOT NULL,
                    window_title TEXT DEFAULT '',
                    category TEXT DEFAULT 'other',
                    duration_sec INTEGER DEFAULT 30,
                    recorded_date TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS skill_usage (
                    skill_id TEXT PRIMARY KEY,
                    runs INTEGER DEFAULT 0,
                    last_used_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    steps_json TEXT NOT NULL,
                    run_count INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS clipboard_history (
                    id TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    preview TEXT NOT NULL,
                    kind TEXT DEFAULT 'text',
                    source_app TEXT DEFAULT '',
                    pinned INTEGER DEFAULT 0,
                    content_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS connected_accounts (
                    provider TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    auth_kind TEXT DEFAULT 'api',
                    account_label TEXT DEFAULT '',
                    creds_enc TEXT DEFAULT '',
                    metadata_json TEXT DEFAULT '{}',
                    status TEXT DEFAULT 'connected',
                    last_checked_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS execution_reflections (
                    id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    app_context TEXT DEFAULT '',
                    action_kind TEXT DEFAULT '',
                    succeeded INTEGER NOT NULL DEFAULT 1,
                    outcome_summary TEXT DEFAULT '',
                    lesson TEXT DEFAULT '',
                    steps_json TEXT DEFAULT '[]',
                    confidence REAL DEFAULT 1.0,
                    hit_count INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_preferences (
                    pref_key TEXT PRIMARY KEY,
                    pref_value TEXT NOT NULL,
                    category TEXT DEFAULT 'general',
                    source TEXT DEFAULT 'observed',
                    confidence REAL DEFAULT 0.8,
                    usage_count INTEGER DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS learned_skills (
                    skill_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'workflow',
                    trigger_patterns_json TEXT DEFAULT '[]',
                    definition_json TEXT NOT NULL,
                    safety_level TEXT DEFAULT 'confirm',
                    run_count INTEGER DEFAULT 0,
                    success_count INTEGER DEFAULT 0,
                    last_error TEXT DEFAULT '',
                    last_used_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS installed_apps (
                    app_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT DEFAULT 'utility',
                    exe_path TEXT DEFAULT '',
                    launch_kind TEXT DEFAULT 'exe',
                    aliases_json TEXT DEFAULT '[]',
                    capabilities_json TEXT DEFAULT '{}',
                    integration_recipe_json TEXT DEFAULT '{}',
                    source TEXT DEFAULT 'scan',
                    last_seen TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_installed_apps_name ON installed_apps(lower(name));
                CREATE INDEX IF NOT EXISTS idx_installed_apps_cat ON installed_apps(lower(category));

                CREATE TABLE IF NOT EXISTS knowledge_entities (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    entity_type TEXT DEFAULT 'concept',
                    aliases_json TEXT DEFAULT '[]',
                    attributes_json TEXT DEFAULT '{}',
                    summary TEXT DEFAULT '',
                    confidence REAL DEFAULT 0.9,
                    mention_count INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_knowledge_entities_name ON knowledge_entities(lower(name), lower(entity_type));

                CREATE TABLE IF NOT EXISTS knowledge_relations (
                    id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL REFERENCES knowledge_entities(id) ON DELETE CASCADE,
                    relation TEXT NOT NULL,
                    target_id TEXT NOT NULL REFERENCES knowledge_entities(id) ON DELETE CASCADE,
                    weight REAL DEFAULT 1.0,
                    metadata_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_knowledge_rel_src ON knowledge_relations(source_id);
                CREATE INDEX IF NOT EXISTS idx_knowledge_rel_tgt ON knowledge_relations(target_id);

                CREATE TABLE IF NOT EXISTS media_artifacts (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    path TEXT NOT NULL,
                    prompt TEXT DEFAULT '',
                    metadata_json TEXT DEFAULT '{}',
                    session_id TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_media_artifacts_kind_time ON media_artifacts(kind, created_at DESC);

                CREATE TABLE IF NOT EXISTS device_meta (
                    meta_key TEXT PRIMARY KEY,
                    meta_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_meta (
                    meta_key TEXT PRIMARY KEY,
                    meta_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS license_codes (
                    code TEXT PRIMARY KEY,
                    batch_index INTEGER,
                    tier TEXT DEFAULT 'standard',
                    code_hash TEXT DEFAULT '',
                    status TEXT DEFAULT 'unused',
                    bound_ip TEXT DEFAULT '',
                    bound_device_id TEXT DEFAULT '',
                    failed_attempts INTEGER DEFAULT 0,
                    last_failed_ip TEXT DEFAULT '',
                    activated_at TEXT DEFAULT '',
                    locked_at TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_license_codes_status ON license_codes(status, batch_index);

                CREATE TABLE IF NOT EXISTS self_learning_sessions (
                    id TEXT PRIMARY KEY,
                    study_date TEXT NOT NULL UNIQUE,
                    device_id TEXT DEFAULT '',
                    status TEXT DEFAULT 'idle',
                    topic TEXT DEFAULT '',
                    active_seconds REAL DEFAULT 0.0,
                    target_seconds REAL DEFAULT 3600.0,
                    cycles_count INTEGER DEFAULT 0,
                    repos_learned INTEGER DEFAULT 0,
                    skills_added INTEGER DEFAULT 0,
                    directives_added INTEGER DEFAULT 0,
                    last_summary TEXT DEFAULT '',
                    started_at TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS self_directives (
                    id TEXT PRIMARY KEY,
                    title TEXT DEFAULT '',
                    directive TEXT NOT NULL,
                    category TEXT DEFAULT 'general',
                    source_repo TEXT DEFAULT '',
                    priority REAL DEFAULT 1.0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    device_id TEXT DEFAULT '',
                    hit_count INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_self_directives_enabled ON self_directives(enabled, priority DESC, updated_at DESC);

                CREATE TABLE IF NOT EXISTS learned_repos (
                    repo_id TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    url TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    stars INTEGER DEFAULT 0,
                    language TEXT DEFAULT '',
                    topics_json TEXT DEFAULT '[]',
                    local_path TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    extracted_skills_json TEXT DEFAULT '[]',
                    device_id TEXT DEFAULT '',
                    last_studied_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_learned_repos_recent ON learned_repos(last_studied_at DESC);

                CREATE TABLE IF NOT EXISTS sync_outbox (
                    id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    operation TEXT DEFAULT 'upsert',
                    payload_json TEXT NOT NULL,
                    status TEXT DEFAULT 'pending',
                    attempts INTEGER DEFAULT 0,
                    last_error TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    synced_at TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sync_outbox_status ON sync_outbox(status, created_at ASC);
                """
            )
            self._ensure_columns(
                "memories",
                {"app_context": "TEXT DEFAULT ''", "updated_at": "TEXT DEFAULT ''"},
            )
            self._ensure_columns(
                "tasks",
                {"subtasks_json": "TEXT DEFAULT '[]'", "source": "TEXT DEFAULT 'manual'"},
            )
            self._ensure_columns(
                "reminders",
                {"repeat_rule": "TEXT DEFAULT ''"},
            )
            self._ensure_columns(
                "license_codes",
                {"tier": "TEXT DEFAULT 'standard'", "code_hash": "TEXT DEFAULT ''"},
            )
            self._init_fts5()
            self._conn.commit()

    def _seed_default_routines(self) -> None:
        with self._lock:
            count = self._conn.execute("SELECT COUNT(*) FROM routines").fetchone()[0]
            if count > 0:
                return
            now = _now_iso()
            defaults = [
                (
                    str(uuid.uuid4()),
                    "وضع الشغل",
                    "briefcase",
                    json.dumps(["WINWORD.EXE", "EXCEL.EXE"]),
                    json.dumps(["https://mail.google.com"]),
                    0,
                    "",
                    "ساعدني في الشغل والمستندات والإيميلات باحترافية وسرعة.",
                    0,
                    "",
                    now,
                ),
                (
                    str(uuid.uuid4()),
                    "وضع المذاكرة",
                    "book",
                    json.dumps([]),
                    json.dumps(["https://notebooklm.google.com"]),
                    0,
                    "aurora-light",
                    "اشرح لي المفاهيم ببساطة واعمل لي ملخصات وجداول مذاكرة.",
                    0,
                    "",
                    now,
                ),
                (
                    str(uuid.uuid4()),
                    "وضع البرمجة",
                    "code",
                    json.dumps(["code"]),
                    json.dumps(["https://github.com"]),
                    0,
                    "midnight-dark",
                    "استخدم وضع التحليل العميق للأكواد وحل الأخطاء التقنية.",
                    0,
                    "",
                    now,
                ),
                (
                    str(uuid.uuid4()),
                    "وضع اللعب",
                    "gamepad",
                    json.dumps([]),
                    json.dumps([]),
                    1,
                    "",
                    "خليك خفيف في زاوية الشاشة وما تقاطعنيش إلا لو ناديتك.",
                    0,
                    "",
                    now,
                ),
            ]
            self._conn.executemany(
                """
                INSERT INTO routines (
                    id, name, icon, apps_json, urls_json, gaming_mode, theme,
                    system_hint, active_count, last_used_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                defaults,
            )
            self._conn.commit()

    # ---------------- Sessions & Messages ----------------
    def create_session(self, title: str = "محادثة جديدة") -> dict[str, Any]:
        sid = str(uuid.uuid4())
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (sid, title, now, now),
            )
            self._conn.commit()
        return {"id": sid, "title": title, "created_at": now, "updated_at": now}

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, title, created_at, updated_at FROM sessions ORDER BY updated_at DESC LIMIT 100"
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            self._conn.commit()

    def get_device_id(self) -> str:
        """Returns a persistent unique device/instance identifier shared across sync queues."""
        with self._lock:
            if self._device_id:
                return self._device_id
            try:
                row = self._conn.execute(
                    "SELECT meta_value FROM app_meta WHERE meta_key = 'device_id' LIMIT 1"
                ).fetchone()
                if row and str(row["meta_value"] or "").strip():
                    self._device_id = str(row["meta_value"]).strip()
                    return self._device_id
                import socket

                host = re.sub(r"[^a-zA-Z0-9_-]+", "-", socket.gethostname() or "soony")[:24].strip("-") or "soony"
                dev_id = f"{host}-{uuid.uuid4().hex[:10]}"
                now = _now_iso()
                self._conn.execute(
                    "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES ('device_id', ?, ?)",
                    (dev_id, now),
                )
                self._conn.commit()
                self._device_id = dev_id
                return dev_id
            except Exception:
                self._device_id = f"soony-{uuid.uuid4().hex[:12]}"
                return self._device_id

    def _enqueue_sync_locked(
        self,
        entity_type: str,
        entity_id: str,
        payload: dict[str, Any],
        *,
        operation: str = "upsert",
    ) -> str:
        """Queues a record change into sync_outbox inside the current DB lock."""
        try:
            oid = str(uuid.uuid4())
            now = _now_iso()
            dev_id = self.get_device_id()
            body = dict(payload or {})
            body.setdefault("device_id", dev_id)
            self._conn.execute(
                """
                INSERT INTO sync_outbox (
                    id, device_id, entity_type, entity_id, operation, payload_json,
                    status, attempts, last_error, created_at, synced_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, '', ?, '', ?)
                """,
                (
                    oid,
                    dev_id,
                    str(entity_type).strip().lower()[:60],
                    str(entity_id).strip()[:160],
                    str(operation).strip().lower()[:20],
                    json.dumps(body, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            return oid
        except Exception:
            return ""

    def queue_sync_event(
        self,
        entity_type: str,
        entity_id: str,
        payload: dict[str, Any],
        *,
        operation: str = "upsert",
    ) -> str:
        with self._lock:
            oid = self._enqueue_sync_locked(entity_type, entity_id, payload, operation=operation)
            self._conn.commit()
            return oid

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        provider: str = "",
        model_used: str = "",
        speed_tier: str = "",
        latency_ms: float = 0.0,
        has_screen: bool = False,
    ) -> dict[str, Any]:
        mid = str(uuid.uuid4())
        now = _now_iso()
        with self._lock:
            exists = self._conn.execute(
                "SELECT 1 FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if not exists:
                short_title = content.strip()[:42] or "محادثة سريعة"
                self._conn.execute(
                    "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (session_id, short_title, now, now),
                )
            else:
                sess = self._conn.execute(
                    "SELECT title FROM sessions WHERE id = ?", (session_id,)
                ).fetchone()
                if sess and sess["title"] == "محادثة جديدة" and role == "user":
                    new_title = content.strip()[:42] or "محادثة جديدة"
                    self._conn.execute(
                        "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                        (new_title, now, session_id),
                    )
                else:
                    self._conn.execute(
                        "UPDATE sessions SET updated_at = ? WHERE id = ?",
                        (now, session_id),
                    )

            self._conn.execute(
                """
                INSERT INTO messages (
                    id, session_id, role, content, provider, model_used,
                    speed_tier, latency_ms, has_screen, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    session_id,
                    role,
                    content,
                    provider,
                    model_used,
                    speed_tier,
                    latency_ms,
                    1 if has_screen else 0,
                    now,
                ),
            )
            self._enqueue_sync_locked(
                "message",
                mid,
                {
                    "id": mid,
                    "session_id": session_id,
                    "role": role,
                    "content": content,
                    "provider": provider,
                    "model_used": model_used,
                    "speed_tier": speed_tier,
                    "latency_ms": latency_ms,
                    "has_screen": bool(has_screen),
                    "created_at": now,
                },
            )
            self._conn.commit()
        return {
            "id": mid,
            "session_id": session_id,
            "role": role,
            "content": content,
            "provider": provider,
            "model_used": model_used,
            "speed_tier": speed_tier,
            "latency_ms": latency_ms,
            "has_screen": has_screen,
            "created_at": now,
        }

    def get_messages(self, session_id: str, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, session_id, role, content, provider, model_used,
                       speed_tier, latency_ms, has_screen, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY created_at ASC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["has_screen"] = bool(d["has_screen"])
                out.append(d)
            return out

    # ---------------- Memories ----------------
    def add_memory(
        self,
        content: str,
        tier: str = "core",
        category: str = "general",
        app_context: str = "",
        enqueue_sync: bool = True,
    ) -> dict[str, Any]:
        mid = str(uuid.uuid4())
        now = _now_iso()
        with self._lock:
            # Avoid exact duplicate memories
            dup = self._conn.execute(
                "SELECT id FROM memories WHERE lower(content) = lower(?) LIMIT 1",
                (content.strip(),),
            ).fetchone()
            if dup:
                return self.get_memory(dup["id"]) or {}
            self._conn.execute(
                """
                INSERT INTO memories (id, content, tier, category, app_context, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (mid, content.strip(), tier, category, app_context, now, now),
            )
            if enqueue_sync:
                self._enqueue_sync_locked(
                    "memory",
                    mid,
                    {
                        "id": mid,
                        "content": content.strip(),
                        "tier": tier,
                        "category": category,
                        "app_context": app_context,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
            self._conn.commit()
        return {
            "id": mid,
            "content": content.strip(),
            "tier": tier,
            "category": category,
            "app_context": app_context,
            "created_at": now,
            "updated_at": now,
        }

    def get_memory(self, memory_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_memories(self, tier: str = "all", query: str = "", limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT id, content, tier, category, app_context, created_at, updated_at FROM memories WHERE 1=1"
            params: list[Any] = []
            if tier and tier != "all":
                sql += " AND tier = ?"
                params.append(tier)
            if query.strip():
                sql += " AND (lower(content) LIKE ? OR lower(category) LIKE ?)"
                q = f"%{query.strip().lower()}%"
                params.extend([q, q])
            sql += " ORDER BY created_at DESC LIMIT ?"
            params.append(limit)
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def update_memory(self, memory_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"content", "tier", "category", "app_context"}
        updates = {k: v for k, v in patch.items() if k in allowed}
        if not updates:
            return self.get_memory(memory_id)
        updates["updated_at"] = _now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [memory_id]
        with self._lock:
            self._conn.execute(f"UPDATE memories SET {cols} WHERE id = ?", vals)
            self._conn.commit()
        return self.get_memory(memory_id)

    def delete_memory(self, memory_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._conn.commit()

    def wipe_memories(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM memories")
            self._conn.commit()

    # ---------------- Tasks ----------------
    def create_task(
        self,
        title: str,
        priority: str = "medium",
        deadline: str = "",
        subtasks: list[dict[str, Any]] | None = None,
        source: str = "manual",
    ) -> dict[str, Any]:
        tid = str(uuid.uuid4())
        now = _now_iso()
        subs = subtasks or []
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tasks (id, title, priority, status, deadline, subtasks_json, source, created_at)
                VALUES (?, ?, ?, 'todo', ?, ?, ?, ?)
                """,
                (tid, title.strip(), priority, deadline, json.dumps(subs, ensure_ascii=False), source, now),
            )
            self._conn.commit()
        return {
            "id": tid,
            "title": title.strip(),
            "priority": priority,
            "status": "todo",
            "deadline": deadline,
            "subtasks": subs,
            "source": source,
            "created_at": now,
        }

    def list_tasks(self, status: str = "all") -> list[dict[str, Any]]:
        with self._lock:
            if status and status != "all":
                rows = self._conn.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM tasks ORDER BY created_at DESC").fetchall()
            result = []
            for r in rows:
                d = dict(r)
                try:
                    d["subtasks"] = json.loads(d.pop("subtasks_json", "[]") or "[]")
                except Exception:
                    d["subtasks"] = []
                result.append(d)
            return result

    def update_task(self, task_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        updates: dict[str, Any] = {}
        for k in ("title", "priority", "status", "deadline"):
            if k in patch:
                updates[k] = patch[k]
        if "subtasks" in patch:
            updates["subtasks_json"] = json.dumps(patch["subtasks"], ensure_ascii=False)
        if not updates:
            return None
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [task_id]
        with self._lock:
            self._conn.execute(f"UPDATE tasks SET {cols} WHERE id = ?", vals)
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["subtasks"] = json.loads(d.pop("subtasks_json", "[]") or "[]")
            return d

    def delete_task(self, task_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            self._conn.commit()

    # ---------------- Reminders ----------------
    def create_reminder(self, title: str, due_at: str, repeat_rule: str = "") -> dict[str, Any]:
        rid = str(uuid.uuid4())
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO reminders (id, title, due_at, status, repeat_rule, created_at)
                VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (rid, title.strip(), due_at, repeat_rule, now),
            )
            self._conn.commit()
        return {
            "id": rid,
            "title": title.strip(),
            "due_at": due_at,
            "status": "pending",
            "repeat_rule": repeat_rule,
            "created_at": now,
        }

    def list_reminders(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reminders ORDER BY due_at ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_due_reminders(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        cutoff = now_iso or _now_iso()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reminders WHERE status = 'pending' AND due_at <= ? ORDER BY due_at ASC",
                (cutoff,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_reminder(self, reminder_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "due_at", "status", "repeat_rule"}
        updates = {k: v for k, v in patch.items() if k in allowed}
        if not updates:
            return None
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [reminder_id]
        with self._lock:
            self._conn.execute(f"UPDATE reminders SET {cols} WHERE id = ?", vals)
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            return dict(row) if row else None

    def delete_reminder(self, reminder_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            self._conn.commit()

    # ---------------- Outputs / Artifacts ----------------
    def create_output(
        self,
        title: str,
        kind: str,
        content: str = "",
        file_path: str = "",
        folder_path: str = "",
    ) -> dict[str, Any]:
        oid = str(uuid.uuid4())
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO outputs (id, title, kind, content, file_path, folder_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (oid, title.strip(), kind, content, file_path, folder_path, now),
            )
            self._conn.commit()
        return {
            "id": oid,
            "title": title.strip(),
            "kind": kind,
            "content": content,
            "file_path": file_path,
            "folder_path": folder_path,
            "created_at": now,
        }

    def list_outputs(self, kind: str = "all", query: str = "") -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM outputs WHERE 1=1"
            params: list[Any] = []
            if kind and kind != "all":
                sql += " AND kind = ?"
                params.append(kind)
            if query.strip():
                sql += " AND (lower(title) LIKE ? OR lower(content) LIKE ?)"
                q = f"%{query.strip().lower()}%"
                params.extend([q, q])
            sql += " ORDER BY created_at DESC LIMIT 100"
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def delete_output(self, output_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM outputs WHERE id = ?", (output_id,))
            self._conn.commit()

    # ---------------- Routines / Modes (عاداتك) ----------------
    def _row_to_routine(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["apps"] = json.loads(d.pop("apps_json", "[]") or "[]")
        d["urls"] = json.loads(d.pop("urls_json", "[]") or "[]")
        d["gaming_mode"] = bool(d["gaming_mode"])
        return d

    def list_routines(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM routines ORDER BY active_count DESC, created_at ASC"
            ).fetchall()
            return [self._row_to_routine(r) for r in rows]

    def get_routine(self, routine_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()
            return self._row_to_routine(row) if row else None

    def create_routine(
        self,
        name: str,
        icon: str = "sparkles",
        apps: list[str] | None = None,
        urls: list[str] | None = None,
        gaming_mode: bool = False,
        theme: str = "",
        system_hint: str = "",
    ) -> dict[str, Any]:
        rid = str(uuid.uuid4())
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO routines (
                    id, name, icon, apps_json, urls_json, gaming_mode, theme,
                    system_hint, active_count, last_used_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, '', ?)
                """,
                (
                    rid,
                    name.strip(),
                    icon,
                    json.dumps(apps or [], ensure_ascii=False),
                    json.dumps(urls or [], ensure_ascii=False),
                    1 if gaming_mode else 0,
                    theme,
                    system_hint,
                    now,
                ),
            )
            self._enqueue_sync_locked(
                "routine",
                rid,
                {
                    "id": rid,
                    "name": name.strip(),
                    "icon": icon,
                    "apps": apps or [],
                    "urls": urls or [],
                    "gaming_mode": bool(gaming_mode),
                    "theme": theme,
                    "system_hint": system_hint,
                    "created_at": now,
                },
            )
            self._conn.commit()
        return self.get_routine(rid) or {}

    def mark_routine_used(self, routine_id: str) -> dict[str, Any] | None:
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                "UPDATE routines SET active_count = active_count + 1, last_used_at = ? WHERE id = ?",
                (now, routine_id),
            )
            self._conn.commit()
        return self.get_routine(routine_id)

    def delete_routine(self, routine_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM routines WHERE id = ?", (routine_id,))
            self._conn.commit()

    # ---------------- Local Activity Tracking ----------------
    def record_activity(
        self,
        process_name: str,
        window_title: str = "",
        category: str = "other",
        duration_sec: int = 30,
        enqueue_sync: bool = True,
    ) -> None:
        if not process_name:
            return
        aid = str(uuid.uuid4())
        today = _today_str()
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO activity_logs (
                    id, process_name, window_title, category, duration_sec, recorded_date, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, process_name, window_title[:120], category, duration_sec, today, now),
            )
            if enqueue_sync:
                self._enqueue_sync_locked(
                    "activity",
                    aid,
                    {
                        "id": aid,
                        "process_name": process_name,
                        "window_title": window_title[:120],
                        "category": category,
                        "duration_sec": duration_sec,
                        "recorded_date": today,
                        "recorded_at": now,
                    },
                )
            self._conn.commit()

    record_activity_log = record_activity

    def get_recent_activity(self, limit: int = 30) -> list[dict[str, Any]]:
        lim = max(1, min(200, int(limit)))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM activity_logs ORDER BY recorded_at DESC LIMIT ?",
                (lim,),
            ).fetchall()
            return [dict(r) for r in rows]

    def prune_old_activity(self, keep_days: int = 30) -> None:
        cutoff = (datetime.now() - timedelta(days=keep_days)).strftime("%Y-%m-%d")
        with self._lock:
            self._conn.execute("DELETE FROM activity_logs WHERE recorded_date < ?", (cutoff,))
            self._conn.commit()

    def get_activity_summary(self, days: int = 1) -> dict[str, Any]:
        since = (datetime.now() - timedelta(days=max(0, days - 1))).strftime("%Y-%m-%d")
        with self._lock:
            apps = self._conn.execute(
                """
                SELECT process_name, category, SUM(duration_sec) AS total_sec
                FROM activity_logs
                WHERE recorded_date >= ?
                GROUP BY process_name, category
                ORDER BY total_sec DESC
                LIMIT 20
                """,
                (since,),
            ).fetchall()
            cats = self._conn.execute(
                """
                SELECT category, SUM(duration_sec) AS total_sec
                FROM activity_logs
                WHERE recorded_date >= ?
                GROUP BY category
                ORDER BY total_sec DESC
                """,
                (since,),
            ).fetchall()
            total_sec = sum(r["total_sec"] for r in cats)
            return {
                "days": days,
                "total_minutes": round(total_sec / 60.0, 1),
                "top_apps": [
                    {
                        "process_name": r["process_name"],
                        "category": r["category"],
                        "minutes": round(r["total_sec"] / 60.0, 1),
                    }
                    for r in apps
                ],
                "by_category": [
                    {
                        "category": r["category"],
                        "minutes": round(r["total_sec"] / 60.0, 1),
                    }
                    for r in cats
                ],
            }

    def clear_activity(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM activity_logs")
            self._conn.commit()

    def record_skill_usage(self, skill_id: str) -> None:
        if not skill_id.strip():
            return
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO skill_usage (skill_id, runs, last_used_at)
                VALUES (?, 1, ?)
                ON CONFLICT(skill_id) DO UPDATE SET
                    runs = runs + 1,
                    last_used_at = excluded.last_used_at
                """,
                (skill_id.strip(), now),
            )
            self._conn.commit()

    def get_skill_usage(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute("SELECT skill_id, runs FROM skill_usage").fetchall()
            return {str(r["skill_id"]): int(r["runs"]) for r in rows}

    # ---------------- Multi-Skill Workflows (سلاسل الأتمتة) ----------------
    def _seed_default_workflows(self) -> None:
        with self._lock:
            cnt = self._conn.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]
            if cnt > 0:
                return
            now = _now_iso()
            defaults = [
                (
                    str(uuid.uuid4()),
                    "فحص صحة الجهاز الصباحي",
                    "يفحص مواصفات الجهاز والبطارية واتصال الإنترنت ومساحة الأقراص دفعة واحدة",
                    json.dumps([
                        {"skill_id": "system.specs", "args": {}},
                        {"skill_id": "system.battery", "args": {}},
                        {"skill_id": "network.internet_check", "args": {}},
                        {"skill_id": "system.disk", "args": {}},
                    ], ensure_ascii=False),
                    0,
                    now,
                ),
                (
                    str(uuid.uuid4()),
                    "تجهيز بيئة البرمجة",
                    "يرتب النوافذ ويفحص البورتات المفتوحة وأعلى البرامج استهلاكاً للرام",
                    json.dumps([
                        {"skill_id": "window.list_open", "args": {}},
                        {"skill_id": "network.open_ports", "args": {}},
                        {"skill_id": "process.top_resources", "args": {}},
                    ], ensure_ascii=False),
                    0,
                    now,
                ),
                (
                    str(uuid.uuid4()),
                    "تنظيف وتأمين الجلسة",
                    "يمسح الحافظة، يفحص مدة تشغيل الجهاز، ويعرض أحدث المخرجات",
                    json.dumps([
                        {"skill_id": "clipboard.clear", "args": {}},
                        {"skill_id": "system.uptime", "args": {}},
                        {"skill_id": "files.recent_outputs", "args": {}},
                    ], ensure_ascii=False),
                    0,
                    now,
                ),
            ]
            self._conn.executemany(
                "INSERT INTO workflows (id, name, description, steps_json, run_count, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                defaults,
            )
            self._conn.commit()

    def _row_to_workflow(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["steps"] = json.loads(d.pop("steps_json", "[]") or "[]")
        return d

    def list_workflows(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM workflows ORDER BY run_count DESC, created_at ASC"
            ).fetchall()
            return [self._row_to_workflow(r) for r in rows]

    def get_workflow(self, workflow_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
            return self._row_to_workflow(row) if row else None

    def create_workflow(self, name: str, description: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
        wid = str(uuid.uuid4())
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO workflows (id, name, description, steps_json, run_count, created_at) VALUES (?, ?, ?, ?, 0, ?)",
                (wid, name.strip(), description.strip(), json.dumps(steps, ensure_ascii=False), now),
            )
            self._conn.commit()
        return self.get_workflow(wid) or {}

    def mark_workflow_run(self, workflow_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._conn.execute("UPDATE workflows SET run_count = run_count + 1 WHERE id = ?", (workflow_id,))
            self._conn.commit()
        return self.get_workflow(workflow_id)

    def delete_workflow(self, workflow_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
            self._conn.commit()

    # ---------------- Smart Clipboard History (الحافظة الذكية) ----------------
    @staticmethod
    def _classify_clipboard_kind(text: str) -> str:
        t = text.strip()
        low = t.lower()
        if low.startswith(("http://", "https://")) and "\n" not in t and " " not in t:
            return "url"
        if (t.startswith("{") and t.endswith("}")) or (t.startswith("[") and t.endswith("]")):
            try:
                json.loads(t)
                return "json"
            except Exception:
                pass
        if "@" in t and " " not in t and "." in t.split("@", 1)[-1]:
            return "email"
        if any(tok in t for tok in ("def ", "function ", "const ", "import ", "=>", "</", "SELECT ", "return ")):
            return "code"
        return "text"

    @staticmethod
    def _is_sensitive_clipboard(text: str) -> bool:
        low = text.lower()
        return any(
            tok in low
            for tok in ("-----begin ", "sk-proj-", "aiza", "ghp_", "gho_", "xoxb-", "password=", "bearer ")
        )

    def record_clipboard_entry(
        self,
        content: str,
        source_app: str = "",
        max_items: int = 50,
    ) -> dict[str, Any] | None:
        clean = content.strip()
        if not clean or len(clean) > 50000 or self._is_sensitive_clipboard(clean):
            return None
        import hashlib

        stored = clean[:10000]
        preview = " ".join(stored.split())[:140]
        kind = self._classify_clipboard_kind(stored)
        c_hash = hashlib.sha256(stored.encode("utf-8", errors="replace")).hexdigest()
        now = _now_iso()
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM clipboard_history WHERE content_hash = ? LIMIT 1",
                (c_hash,),
            ).fetchone()
            if existing:
                cid = str(existing["id"])
                self._conn.execute(
                    "UPDATE clipboard_history SET created_at = ?, source_app = COALESCE(NULLIF(?, ''), source_app) WHERE id = ?",
                    (now, source_app, cid),
                )
                self._conn.commit()
                return self.get_clipboard_entry(cid)

            cid = str(uuid.uuid4())
            self._conn.execute(
                """
                INSERT INTO clipboard_history (id, content, preview, kind, source_app, pinned, content_hash, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (cid, stored, preview, kind, source_app[:64], c_hash, now),
            )
            self._conn.execute(
                """
                DELETE FROM clipboard_history
                WHERE pinned = 0 AND id NOT IN (
                    SELECT id FROM clipboard_history WHERE pinned = 0 ORDER BY created_at DESC LIMIT ?
                )
                """,
                (max_items,),
            )
            self._conn.commit()
        return self.get_clipboard_entry(cid)

    def get_clipboard_entry(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM clipboard_history WHERE id = ?", (item_id,)).fetchone()
            return dict(row) if row else None

    def list_clipboard_history(
        self,
        query: str = "",
        kind: str = "all",
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        sql = "SELECT id, content, preview, kind, source_app, pinned, created_at FROM clipboard_history WHERE 1=1"
        params: list[Any] = []
        if kind and kind != "all":
            sql += " AND kind = ?"
            params.append(kind)
        if query.strip():
            sql += " AND lower(content) LIKE ?"
            params.append(f"%{query.strip().lower()}%")
        sql += " ORDER BY pinned DESC, created_at DESC LIMIT ?"
        params.append(max(1, min(100, limit)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def toggle_clipboard_pin(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._conn.execute(
                "UPDATE clipboard_history SET pinned = CASE WHEN pinned = 1 THEN 0 ELSE 1 END WHERE id = ?",
                (item_id,),
            )
            self._conn.commit()
        return self.get_clipboard_entry(item_id)

    def delete_clipboard_entry(self, item_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM clipboard_history WHERE id = ?", (item_id,))
            self._conn.commit()

    def clear_clipboard_history(self, keep_pinned: bool = True) -> None:
        with self._lock:
            if keep_pinned:
                self._conn.execute("DELETE FROM clipboard_history WHERE pinned = 0")
            else:
                self._conn.execute("DELETE FROM clipboard_history")
            self._conn.commit()

    # ---------------- Command Palette Fuzzy Search (Ctrl+K) ----------------
    def search_all(self, query: str) -> dict[str, list[dict[str, Any]]]:
        q = f"%{query.strip().lower()}%"
        with self._lock:
            sessions = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT id, title, updated_at FROM sessions WHERE lower(title) LIKE ? ORDER BY updated_at DESC LIMIT 8",
                    (q,),
                ).fetchall()
            ]
            memories = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT id, content, tier, category FROM memories WHERE lower(content) LIKE ? ORDER BY created_at DESC LIMIT 8",
                    (q,),
                ).fetchall()
            ]
            tasks = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT id, title, status, priority FROM tasks WHERE lower(title) LIKE ? ORDER BY created_at DESC LIMIT 8",
                    (q,),
                ).fetchall()
            ]
            outputs = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT id, title, kind, file_path FROM outputs WHERE lower(title) LIKE ? OR lower(content) LIKE ? ORDER BY created_at DESC LIMIT 8",
                    (q, q),
                ).fetchall()
            ]
            workflows = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT id, name, description, run_count FROM workflows WHERE lower(name) LIKE ? OR lower(description) LIKE ? ORDER BY run_count DESC LIMIT 6",
                    (q, q),
                ).fetchall()
            ]
            learned_skills = [
                self._row_to_learned_skill(r)
                for r in self._conn.execute(
                    "SELECT * FROM learned_skills WHERE lower(name) LIKE ? OR lower(description) LIKE ? OR lower(trigger_patterns_json) LIKE ? ORDER BY run_count DESC LIMIT 6",
                    (q, q, q),
                ).fetchall()
            ]
            reflections = [
                self._row_to_reflection(r)
                for r in self._conn.execute(
                    "SELECT * FROM execution_reflections WHERE lower(goal) LIKE ? OR lower(lesson) LIKE ? OR lower(app_context) LIKE ? ORDER BY updated_at DESC LIMIT 6",
                    (q, q, q),
                ).fetchall()
            ]
            return {
                "sessions": sessions,
                "memories": memories,
                "tasks": tasks,
                "outputs": outputs,
                "workflows": workflows,
                "learned_skills": learned_skills,
                "reflections": reflections,
            }

    # ---------------- Connected Accounts Vault (حسابات المستخدم المربوطة) ----------------
    def upsert_connected_account(
        self,
        provider: str,
        display_name: str,
        *,
        auth_kind: str = "api",
        account_label: str = "",
        creds_enc: str = "",
        metadata: dict[str, Any] | None = None,
        status: str = "connected",
    ) -> dict[str, Any]:
        key = provider.strip().lower()
        now = _now_iso()
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock:
            existing = self._conn.execute(
                "SELECT created_at FROM connected_accounts WHERE provider = ?",
                (key,),
            ).fetchone()
            created = str(existing["created_at"]) if existing else now
            self._conn.execute(
                """
                INSERT INTO connected_accounts
                    (provider, display_name, auth_kind, account_label, creds_enc, metadata_json, status, last_checked_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider) DO UPDATE SET
                    display_name = excluded.display_name,
                    auth_kind = excluded.auth_kind,
                    account_label = CASE WHEN excluded.account_label != '' THEN excluded.account_label ELSE connected_accounts.account_label END,
                    creds_enc = CASE WHEN excluded.creds_enc != '' THEN excluded.creds_enc ELSE connected_accounts.creds_enc END,
                    metadata_json = excluded.metadata_json,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (key, display_name, auth_kind, account_label.strip(), creds_enc, meta_str, status, now, created, now),
            )
            self._conn.commit()
        return self.get_connected_account_raw(key) or {}

    def get_connected_account_raw(self, provider: str) -> dict[str, Any] | None:
        key = provider.strip().lower()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM connected_accounts WHERE provider = ?",
                (key,),
            ).fetchone()
            if not row:
                return None
            out = dict(row)
            try:
                out["metadata"] = json.loads(out.pop("metadata_json") or "{}")
            except Exception:
                out["metadata"] = {}
            return out

    def list_connected_accounts_raw(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM connected_accounts ORDER BY updated_at DESC"
            ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                try:
                    item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
                except Exception:
                    item["metadata"] = {}
                out.append(item)
            return out

    def mark_account_checked(
        self, provider: str, status: str, metadata: dict[str, Any] | None = None
    ) -> None:
        key = provider.strip().lower()
        now = _now_iso()
        with self._lock:
            if metadata is not None:
                self._conn.execute(
                    "UPDATE connected_accounts SET status = ?, metadata_json = ?, last_checked_at = ?, updated_at = ? WHERE provider = ?",
                    (status, json.dumps(metadata, ensure_ascii=False), now, now, key),
                )
            else:
                self._conn.execute(
                    "UPDATE connected_accounts SET status = ?, last_checked_at = ?, updated_at = ? WHERE provider = ?",
                    (status, now, now, key),
                )
            self._conn.commit()

    def delete_connected_account(self, provider: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM connected_accounts WHERE provider = ?", (provider.strip().lower(),))
            self._conn.commit()

    # ---------------- Episodic Reflections (التعلم من التنفيذ) ----------------
    @staticmethod
    def _row_to_reflection(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["succeeded"] = bool(d.get("succeeded", 0))
        try:
            d["steps"] = json.loads(d.pop("steps_json", "[]") or "[]")
        except Exception:
            d["steps"] = []
        return d

    def record_execution_reflection(
        self,
        goal: str,
        *,
        app_context: str = "",
        action_kind: str = "",
        succeeded: bool = True,
        outcome_summary: str = "",
        lesson: str = "",
        steps: list[Any] | None = None,
        confidence: float = 1.0,
    ) -> dict[str, Any]:
        clean_goal = (goal or "").strip()[:500]
        if not clean_goal:
            return {}
        clean_app = (app_context or "").strip().lower()[:80]
        clean_kind = (action_kind or "").strip().lower()[:60]
        clean_outcome = (outcome_summary or "").strip()[:600]
        clean_lesson = (lesson or "").strip()[:600]
        steps_s = json.dumps((steps or [])[:15], ensure_ascii=False)
        now = _now_iso()
        ok_int = 1 if succeeded else 0
        conf = max(0.0, min(1.0, float(confidence)))

        with self._lock:
            existing = self._conn.execute(
                """
                SELECT id FROM execution_reflections
                WHERE lower(goal) = lower(?) AND lower(app_context) = lower(?) AND succeeded = ?
                ORDER BY updated_at DESC LIMIT 1
                """,
                (clean_goal, clean_app, ok_int),
            ).fetchone()
            if existing:
                rid = str(existing["id"])
                self._conn.execute(
                    """
                    UPDATE execution_reflections
                    SET action_kind = COALESCE(NULLIF(?, ''), action_kind),
                        outcome_summary = COALESCE(NULLIF(?, ''), outcome_summary),
                        lesson = COALESCE(NULLIF(?, ''), lesson),
                        steps_json = ?,
                        confidence = ?,
                        hit_count = hit_count + 1,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (clean_kind, clean_outcome, clean_lesson, steps_s, conf, now, rid),
                )
            else:
                rid = str(uuid.uuid4())
                self._conn.execute(
                    """
                    INSERT INTO execution_reflections (
                        id, goal, app_context, action_kind, succeeded, outcome_summary,
                        lesson, steps_json, confidence, hit_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        rid,
                        clean_goal,
                        clean_app,
                        clean_kind,
                        ok_int,
                        clean_outcome,
                        clean_lesson,
                        steps_s,
                        conf,
                        now,
                        now,
                    ),
                )
                self._conn.execute(
                    """
                    DELETE FROM execution_reflections
                    WHERE id NOT IN (
                        SELECT id FROM execution_reflections ORDER BY updated_at DESC LIMIT 500
                    )
                    """
                )
            self._enqueue_sync_locked(
                "execution_reflection",
                rid,
                {
                    "id": rid,
                    "goal": clean_goal,
                    "app_context": clean_app,
                    "action_kind": clean_kind,
                    "succeeded": bool(succeeded),
                    "outcome_summary": clean_outcome,
                    "lesson": clean_lesson,
                    "confidence": conf,
                    "updated_at": now,
                },
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM execution_reflections WHERE id = ?", (rid,)).fetchone()
            return self._row_to_reflection(row) if row else {}

    def list_execution_reflections(
        self,
        query: str = "",
        *,
        app_context: str = "",
        limit: int = 30,
        succeeded_only: bool = False,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM execution_reflections WHERE 1=1"
        params: list[Any] = []
        if succeeded_only:
            sql += " AND succeeded = 1"
        if app_context.strip():
            sql += " AND lower(app_context) = ?"
            params.append(app_context.strip().lower())
        if query.strip():
            q = f"%{query.strip().lower()}%"
            sql += " AND (lower(goal) LIKE ? OR lower(lesson) LIKE ? OR lower(outcome_summary) LIKE ? OR lower(app_context) LIKE ?)"
            params.extend([q, q, q, q])
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_reflection(r) for r in rows]

    def search_relevant_reflections(
        self,
        query: str,
        *,
        app_context: str = "",
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        import re as _re

        tokens = {
            t.lower()
            for t in _re.findall(r"[A-Za-z0-9_.\u0621-\u064a]{2,}", query or "")
        }
        app_low = (app_context or "").strip().lower()
        candidates = self.list_execution_reflections(limit=120)
        scored: list[tuple[float, dict[str, Any]]] = []
        for item in candidates:
            hay = " ".join(
                [
                    str(item.get("goal", "")),
                    str(item.get("lesson", "")),
                    str(item.get("outcome_summary", "")),
                    str(item.get("app_context", "")),
                ]
            ).lower()
            score = 0.0
            if app_low and str(item.get("app_context", "")).lower() == app_low:
                score += 4.0
            if tokens:
                hits = sum(1 for tok in tokens if tok in hay)
                score += hits * 1.5
            if not tokens and not app_low:
                score += 1.0
            if score <= 0:
                continue
            score += min(3.0, float(item.get("hit_count", 1)) * 0.4)
            if not item.get("succeeded") and item.get("lesson"):
                score += 0.6  # Failure workarounds are high-value to prevent repeating mistakes
            scored.append((score, item))
        scored.sort(key=lambda pair: (pair[0], pair[1].get("updated_at", "")), reverse=True)
        return [item for _, item in scored[: max(1, min(20, int(limit)))]]

    def delete_execution_reflection(self, reflection_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM execution_reflections WHERE id = ?", (reflection_id,))
            self._conn.commit()

    def list_reflections(
        self,
        query: str = "",
        *,
        app_context: str = "",
        limit: int = 30,
        succeeded_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Alias for list_execution_reflections used by prompt-context providers."""
        return self.list_execution_reflections(
            query=query,
            app_context=app_context,
            limit=limit,
            succeeded_only=succeeded_only,
        )

    # ---------------- Structured User Preferences (تفضيلات المستخدم) ----------------
    def upsert_user_preference(
        self,
        pref_key: str,
        pref_value: str,
        *,
        category: str = "general",
        source: str = "observed",
        confidence: float = 0.85,
    ) -> dict[str, Any]:
        key = pref_key.strip().lower()[:100]
        val = str(pref_value).strip()[:500]
        if not key or not val:
            return {}
        now = _now_iso()
        conf = max(0.0, min(1.0, float(confidence)))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO user_preferences (pref_key, pref_value, category, source, confidence, usage_count, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(pref_key) DO UPDATE SET
                    pref_value = excluded.pref_value,
                    category = excluded.category,
                    source = excluded.source,
                    confidence = CASE WHEN excluded.confidence > user_preferences.confidence THEN excluded.confidence ELSE user_preferences.confidence END,
                    usage_count = user_preferences.usage_count + 1,
                    updated_at = excluded.updated_at
                """,
                (key, val, category.strip().lower()[:40], source.strip().lower()[:30], conf, now),
            )
            self._enqueue_sync_locked(
                "user_preference",
                key,
                {
                    "pref_key": key,
                    "pref_value": val,
                    "category": category.strip().lower()[:40],
                    "source": source.strip().lower()[:30],
                    "confidence": conf,
                    "updated_at": now,
                },
            )
            self._conn.commit()
        return self.get_user_preference(key) or {}

    def get_user_preference(self, pref_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM user_preferences WHERE pref_key = ?",
                (pref_key.strip().lower(),),
            ).fetchone()
            return dict(row) if row else None

    def list_user_preferences(self, category: str = "all", limit: int = 50) -> list[dict[str, Any]]:
        sql = "SELECT * FROM user_preferences WHERE 1=1"
        params: list[Any] = []
        if category and category != "all":
            sql += " AND category = ?"
            params.append(category.strip().lower())
        sql += " ORDER BY usage_count DESC, updated_at DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def delete_user_preference(self, pref_key: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM user_preferences WHERE pref_key = ?", (pref_key.strip().lower(),))
            self._conn.commit()

    # ---------------- Dynamic Learned Skills / Playbooks (المهارات المكتسبة) ----------------
    @staticmethod
    def _row_to_learned_skill(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["trigger_patterns"] = json.loads(d.pop("trigger_patterns_json", "[]") or "[]")
        except Exception:
            d["trigger_patterns"] = []
        try:
            d["definition"] = json.loads(d.pop("definition_json", "{}") or "{}")
        except Exception:
            d["definition"] = {}
        return d

    def save_learned_skill(
        self,
        skill_id: str,
        name: str,
        *,
        description: str = "",
        kind: str = "workflow",
        trigger_patterns: list[str] | None = None,
        definition: dict[str, Any] | None = None,
        safety_level: str = "confirm",
    ) -> dict[str, Any]:
        sid = skill_id.strip().lower()[:100]
        if not sid:
            return {}
        now = _now_iso()
        trig_json = json.dumps([str(t).strip() for t in (trigger_patterns or []) if str(t).strip()], ensure_ascii=False)
        def_json = json.dumps(definition or {}, ensure_ascii=False)
        safe_lvl = safety_level if safety_level in {"safe", "confirm", "restricted"} else "confirm"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO learned_skills (
                    skill_id, name, description, kind, trigger_patterns_json,
                    definition_json, safety_level, run_count, success_count,
                    last_error, last_used_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, '', '', ?, ?)
                ON CONFLICT(skill_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    kind = excluded.kind,
                    trigger_patterns_json = excluded.trigger_patterns_json,
                    definition_json = excluded.definition_json,
                    safety_level = excluded.safety_level,
                    updated_at = excluded.updated_at
                """,
                (
                    sid,
                    name.strip()[:120] or sid,
                    description.strip()[:500],
                    kind.strip().lower()[:30],
                    trig_json,
                    def_json,
                    safe_lvl,
                    now,
                    now,
                ),
            )
            self._enqueue_sync_locked(
                "learned_skill",
                sid,
                {
                    "skill_id": sid,
                    "name": name.strip()[:120] or sid,
                    "description": description.strip()[:500],
                    "kind": kind.strip().lower()[:30],
                    "trigger_patterns": [str(t).strip() for t in (trigger_patterns or []) if str(t).strip()],
                    "definition": definition or {},
                    "safety_level": safe_lvl,
                    "updated_at": now,
                },
            )
            self._conn.commit()
        return self.get_learned_skill(sid) or {}

    def get_learned_skill(self, skill_id_or_name: str) -> dict[str, Any] | None:
        key = (skill_id_or_name or "").strip().lower()
        if not key:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM learned_skills WHERE lower(skill_id) = ? OR lower(name) = ? LIMIT 1",
                (key, key),
            ).fetchone()
            return self._row_to_learned_skill(row) if row else None

    def list_learned_skills(self, query: str = "", limit: int = 100) -> list[dict[str, Any]]:
        sql = "SELECT * FROM learned_skills WHERE 1=1"
        params: list[Any] = []
        if query.strip():
            q = f"%{query.strip().lower()}%"
            sql += " AND (lower(skill_id) LIKE ? OR lower(name) LIKE ? OR lower(description) LIKE ? OR lower(trigger_patterns_json) LIKE ?)"
            params.extend([q, q, q, q])
        sql += " ORDER BY run_count DESC, updated_at DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_learned_skill(r) for r in rows]

    def mark_learned_skill_run(
        self,
        skill_id: str,
        *,
        succeeded: bool = True,
        error: str = "",
    ) -> dict[str, Any] | None:
        sid = skill_id.strip().lower()
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE learned_skills
                SET run_count = run_count + 1,
                    success_count = success_count + ?,
                    last_error = ?,
                    last_used_at = ?,
                    updated_at = ?
                WHERE lower(skill_id) = ?
                """,
                (1 if succeeded else 0, (error or "")[:400] if not succeeded else "", now, now, sid),
            )
            self._conn.commit()
        return self.get_learned_skill(sid)

    def delete_learned_skill(self, skill_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM learned_skills WHERE lower(skill_id) = ?", (skill_id.strip().lower(),))
            self._conn.commit()

    # ---------------- FTS5 Cross-Table Search ----------------
    @staticmethod
    def _build_fts_query(query: str) -> str:
        import re as _re

        tokens = [
            t.strip()
            for t in _re.findall(r"[A-Za-z0-9_\u0621-\u064a]{2,}", query or "")
            if t.strip()
        ]
        if not tokens:
            raw = (query or "").replace('"', " ").strip()
            return f'"{raw}"' if raw else ""
        parts = [f'"{tok}"*' for tok in tokens[:8]]
        return " OR ".join(parts)

    def search_all_fts(self, query: str, limit: int = 12) -> dict[str, Any]:
        q_clean = (query or "").strip()
        lim = max(1, min(50, int(limit)))
        if not q_clean:
            return {
                "query": "",
                "fts5_used": self._fts5_enabled,
                "messages": [],
                "memories": [],
                "apps": [],
                "skills": [],
                "knowledge": [],
                "total_hits": 0,
            }

        fts_expr = self._build_fts_query(q_clean)
        messages: list[dict[str, Any]] = []
        memories: list[dict[str, Any]] = []
        apps: list[dict[str, Any]] = []
        skills: list[dict[str, Any]] = []
        knowledge: list[dict[str, Any]] = []
        fts_used = False

        with self._lock:
            if self._fts5_enabled and fts_expr:
                try:
                    messages = [
                        dict(r)
                        for r in self._conn.execute(
                            """
                            SELECT m.id, m.session_id, s.title AS session_title, m.role, m.content, m.created_at
                            FROM fts_messages f
                            JOIN messages m ON m.id = f.item_id
                            LEFT JOIN sessions s ON s.id = m.session_id
                            WHERE fts_messages MATCH ?
                            ORDER BY bm25(fts_messages), m.created_at DESC
                            LIMIT ?
                            """,
                            (fts_expr, lim),
                        ).fetchall()
                    ]
                    memories = [
                        dict(r)
                        for r in self._conn.execute(
                            """
                            SELECT mem.id, mem.tier, mem.category, mem.content, mem.app_context, mem.created_at
                            FROM fts_memories f
                            JOIN memories mem ON mem.id = f.item_id
                            WHERE fts_memories MATCH ?
                            ORDER BY bm25(fts_memories), mem.created_at DESC
                            LIMIT ?
                            """,
                            (fts_expr, lim),
                        ).fetchall()
                    ]
                    apps = [
                        self._row_to_installed_app(r)
                        for r in self._conn.execute(
                            """
                            SELECT a.*
                            FROM fts_apps f
                            JOIN installed_apps a ON a.app_id = f.item_id
                            WHERE fts_apps MATCH ?
                            ORDER BY bm25(fts_apps), a.name ASC
                            LIMIT ?
                            """,
                            (fts_expr, lim),
                        ).fetchall()
                    ]
                    skills = [
                        self._row_to_learned_skill(r)
                        for r in self._conn.execute(
                            """
                            SELECT sk.*
                            FROM fts_skills f
                            JOIN learned_skills sk ON sk.skill_id = f.item_id
                            WHERE fts_skills MATCH ?
                            ORDER BY bm25(fts_skills), sk.run_count DESC
                            LIMIT ?
                            """,
                            (fts_expr, lim),
                        ).fetchall()
                    ]
                    knowledge = [
                        self._row_to_knowledge_entity(r)
                        for r in self._conn.execute(
                            """
                            SELECT k.*
                            FROM fts_knowledge f
                            JOIN knowledge_entities k ON k.id = f.item_id
                            WHERE fts_knowledge MATCH ?
                            ORDER BY bm25(fts_knowledge), k.mention_count DESC
                            LIMIT ?
                            """,
                            (fts_expr, lim),
                        ).fetchall()
                    ]
                    fts_used = True
                except sqlite3.Error:
                    fts_used = False

            like_q = f"%{q_clean.lower()}%"
            if not messages:
                messages = [
                    dict(r)
                    for r in self._conn.execute(
                        """
                        SELECT m.id, m.session_id, s.title AS session_title, m.role, m.content, m.created_at
                        FROM messages m
                        LEFT JOIN sessions s ON s.id = m.session_id
                        WHERE lower(m.content) LIKE ?
                        ORDER BY m.created_at DESC
                        LIMIT ?
                        """,
                        (like_q, lim),
                    ).fetchall()
                ]
            if not memories:
                memories = [
                    dict(r)
                    for r in self._conn.execute(
                        "SELECT id, tier, category, content, app_context, created_at FROM memories WHERE lower(content) LIKE ? ORDER BY created_at DESC LIMIT ?",
                        (like_q, lim),
                    ).fetchall()
                ]
            if not apps:
                apps = self.list_installed_apps(query=q_clean, limit=lim)
            if not skills:
                skills = self.list_learned_skills(query=q_clean, limit=lim)
            if not knowledge:
                knowledge = [
                    self._row_to_knowledge_entity(r)
                    for r in self._conn.execute(
                        """
                        SELECT * FROM knowledge_entities
                        WHERE lower(name) LIKE ? OR lower(aliases_json) LIKE ? OR lower(summary) LIKE ?
                        ORDER BY mention_count DESC, updated_at DESC
                        LIMIT ?
                        """,
                        (like_q, like_q, like_q, lim),
                    ).fetchall()
                ]

        total = len(messages) + len(memories) + len(apps) + len(skills) + len(knowledge)
        return {
            "query": q_clean,
            "fts5_used": fts_used,
            "messages": messages,
            "memories": memories,
            "apps": apps,
            "skills": skills,
            "knowledge": knowledge,
            "total_hits": total,
        }

    # ---------------- Installed PC Apps Registry ----------------
    @staticmethod
    def _row_to_installed_app(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["aliases"] = json.loads(d.pop("aliases_json", "[]") or "[]")
        except Exception:
            d["aliases"] = []
        try:
            d["capabilities"] = json.loads(d.pop("capabilities_json", "{}") or "{}")
        except Exception:
            d["capabilities"] = {}
        try:
            d["integration_recipe"] = json.loads(d.pop("integration_recipe_json", "{}") or "{}")
        except Exception:
            d["integration_recipe"] = {}
        return d

    def upsert_installed_app(
        self,
        app_id: str,
        name: str,
        *,
        category: str = "utility",
        exe_path: str = "",
        launch_kind: str = "exe",
        aliases: list[str] | None = None,
        capabilities: dict[str, Any] | None = None,
        integration_recipe: dict[str, Any] | None = None,
        source: str = "scan",
    ) -> dict[str, Any]:
        aid = (app_id or name).strip().lower()[:140]
        if not aid:
            return {}
        now = _now_iso()
        aliases_list = [str(a).strip() for a in (aliases or []) if str(a).strip()]
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO installed_apps (
                    app_id, name, category, exe_path, launch_kind, aliases_json,
                    capabilities_json, integration_recipe_json, source, last_seen, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(app_id) DO UPDATE SET
                    name = excluded.name,
                    category = CASE WHEN excluded.category != '' THEN excluded.category ELSE installed_apps.category END,
                    exe_path = CASE WHEN excluded.exe_path != '' THEN excluded.exe_path ELSE installed_apps.exe_path END,
                    launch_kind = CASE WHEN excluded.launch_kind != '' THEN excluded.launch_kind ELSE installed_apps.launch_kind END,
                    aliases_json = excluded.aliases_json,
                    capabilities_json = excluded.capabilities_json,
                    integration_recipe_json = excluded.integration_recipe_json,
                    source = excluded.source,
                    last_seen = excluded.last_seen,
                    updated_at = excluded.updated_at
                """,
                (
                    aid,
                    (name or aid).strip()[:160],
                    (category or "utility").strip().lower()[:50],
                    (exe_path or "").strip()[:500],
                    (launch_kind or "exe").strip().lower()[:30],
                    json.dumps(aliases_list, ensure_ascii=False),
                    json.dumps(capabilities or {}, ensure_ascii=False),
                    json.dumps(integration_recipe or {}, ensure_ascii=False),
                    (source or "scan").strip().lower()[:40],
                    now,
                    now,
                ),
            )
            self._enqueue_sync_locked(
                "installed_app",
                aid,
                {
                    "app_id": aid,
                    "name": (name or aid).strip()[:160],
                    "category": (category or "utility").strip().lower()[:50],
                    "exe_path": (exe_path or "").strip()[:500],
                    "launch_kind": (launch_kind or "exe").strip().lower()[:30],
                    "aliases": aliases_list,
                    "source": (source or "scan").strip().lower()[:40],
                    "updated_at": now,
                },
            )
            self._conn.commit()
        return self.get_installed_app(aid) or {}

    def bulk_upsert_installed_apps(self, apps: list[dict[str, Any]]) -> int:
        if not apps:
            return 0
        now = _now_iso()
        rows_to_write: list[tuple[Any, ...]] = []
        for app in apps:
            aid = str(app.get("app_id") or app.get("id") or app.get("name") or "").strip().lower()[:140]
            if not aid:
                continue
            aliases = [str(a).strip() for a in (app.get("aliases") or []) if str(a).strip()]
            caps = app.get("capabilities") or {}
            recipe = app.get("integration_recipe") or {}
            rows_to_write.append(
                (
                    aid,
                    str(app.get("name") or aid).strip()[:160],
                    str(app.get("category") or "utility").strip().lower()[:50],
                    str(app.get("exe_path") or "").strip()[:500],
                    str(app.get("launch_kind") or "exe").strip().lower()[:30],
                    json.dumps(aliases, ensure_ascii=False),
                    json.dumps(caps, ensure_ascii=False),
                    json.dumps(recipe, ensure_ascii=False),
                    str(app.get("source") or "scan").strip().lower()[:40],
                    now,
                    now,
                )
            )
        if not rows_to_write:
            return 0
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO installed_apps (
                    app_id, name, category, exe_path, launch_kind, aliases_json,
                    capabilities_json, integration_recipe_json, source, last_seen, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(app_id) DO UPDATE SET
                    name = excluded.name,
                    category = CASE WHEN excluded.category != '' THEN excluded.category ELSE installed_apps.category END,
                    exe_path = CASE WHEN excluded.exe_path != '' THEN excluded.exe_path ELSE installed_apps.exe_path END,
                    launch_kind = CASE WHEN excluded.launch_kind != '' THEN excluded.launch_kind ELSE installed_apps.launch_kind END,
                    aliases_json = excluded.aliases_json,
                    capabilities_json = excluded.capabilities_json,
                    integration_recipe_json = excluded.integration_recipe_json,
                    source = excluded.source,
                    last_seen = excluded.last_seen,
                    updated_at = excluded.updated_at
                """,
                rows_to_write,
            )
            self._conn.commit()
        return len(rows_to_write)

    def get_installed_app(self, app_id_or_name: str) -> dict[str, Any] | None:
        key = (app_id_or_name or "").strip().lower()
        if not key:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM installed_apps
                WHERE lower(app_id) = ? OR lower(name) = ? OR lower(aliases_json) LIKE ?
                ORDER BY CASE WHEN lower(app_id) = ? THEN 0 WHEN lower(name) = ? THEN 1 ELSE 2 END
                LIMIT 1
                """,
                (key, key, f'%"{key}"%', key, key),
            ).fetchone()
            return self._row_to_installed_app(row) if row else None

    def list_installed_apps(
        self,
        query: str = "",
        *,
        category: str = "all",
        limit: int = 250,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM installed_apps WHERE 1=1"
        params: list[Any] = []
        if category and category != "all":
            sql += " AND lower(category) = ?"
            params.append(category.strip().lower())
        if query.strip():
            q = f"%{query.strip().lower()}%"
            sql += " AND (lower(app_id) LIKE ? OR lower(name) LIKE ? OR lower(aliases_json) LIKE ? OR lower(exe_path) LIKE ? OR lower(capabilities_json) LIKE ?)"
            params.extend([q, q, q, q, q])
        sql += " ORDER BY name COLLATE NOCASE ASC LIMIT ?"
        params.append(max(1, min(1000, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_installed_app(r) for r in rows]

    # ---------------- Media & Generated Artifacts Registry ----------------
    @staticmethod
    def _row_to_media_artifact(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
        except Exception:
            d["metadata"] = {}
        return d

    def upsert_media_artifact(
        self,
        kind: str,
        path: str,
        *,
        title: str = "",
        prompt: str = "",
        metadata: dict[str, Any] | None = None,
        session_id: str = "",
    ) -> dict[str, Any]:
        clean_path = str(path or "").strip()
        if not clean_path:
            return {}
        clean_kind = (kind or "file").strip().lower()[:30]
        now = _now_iso()
        meta_s = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM media_artifacts WHERE lower(path) = lower(?) LIMIT 1",
                (clean_path,),
            ).fetchone()
            if existing:
                mid = str(existing["id"])
                self._conn.execute(
                    """
                    UPDATE media_artifacts
                    SET kind = ?, title = COALESCE(NULLIF(?, ''), title), prompt = COALESCE(NULLIF(?, ''), prompt),
                        metadata_json = ?, session_id = COALESCE(NULLIF(?, ''), session_id), created_at = ?
                    WHERE id = ?
                    """,
                    (clean_kind, title.strip()[:200], prompt.strip()[:500], meta_s, session_id.strip()[:80], now, mid),
                )
            else:
                mid = str(uuid.uuid4())
                self._conn.execute(
                    """
                    INSERT INTO media_artifacts (id, kind, title, path, prompt, metadata_json, session_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (mid, clean_kind, (title or Path(clean_path).name).strip()[:200], clean_path, prompt.strip()[:500], meta_s, session_id.strip()[:80], now),
                )
            self._enqueue_sync_locked(
                "media_artifact",
                mid,
                {
                    "id": mid,
                    "kind": clean_kind,
                    "title": (title or Path(clean_path).name).strip()[:200],
                    "path": clean_path,
                    "prompt": prompt.strip()[:500],
                    "metadata": metadata or {},
                    "session_id": session_id.strip()[:80],
                    "created_at": now,
                },
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM media_artifacts WHERE id = ?", (mid,)).fetchone()
            return self._row_to_media_artifact(row) if row else {}

    def list_media_artifacts(self, kind: str = "all", limit: int = 30) -> list[dict[str, Any]]:
        sql = "SELECT * FROM media_artifacts WHERE 1=1"
        params: list[Any] = []
        if kind and kind != "all":
            sql += " AND lower(kind) = ?"
            params.append(kind.strip().lower())
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_media_artifact(r) for r in rows]

    def get_latest_media_artifact(self, kind: str = "all") -> dict[str, Any] | None:
        rows = self.list_media_artifacts(kind=kind, limit=1)
        return rows[0] if rows else None

    def record_media_artifact(
        self,
        kind: str,
        path: str,
        *,
        title: str = "",
        prompt: str = "",
        metadata: dict[str, Any] | None = None,
        session_id: str = "",
    ) -> dict[str, Any]:
        return self.upsert_media_artifact(
            kind=kind,
            path=path,
            title=title,
            prompt=prompt,
            metadata=metadata,
            session_id=session_id,
        )

    add_media_artifact = record_media_artifact

    # ---------------- Personal Knowledge Graph ----------------
    @staticmethod
    def _row_to_knowledge_entity(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["aliases"] = json.loads(d.pop("aliases_json", "[]") or "[]")
        except Exception:
            d["aliases"] = []
        try:
            d["attributes"] = json.loads(d.pop("attributes_json", "{}") or "{}")
        except Exception:
            d["attributes"] = {}
        return d

    def upsert_knowledge_entity(
        self,
        name: str,
        *,
        entity_type: str = "concept",
        aliases: list[str] | None = None,
        attributes: dict[str, Any] | None = None,
        summary: str = "",
        confidence: float = 0.9,
    ) -> dict[str, Any]:
        clean_name = (name or "").strip()[:160]
        if not clean_name:
            return {}
        etype = (entity_type or "concept").strip().lower()[:40]
        now = _now_iso()
        conf = max(0.0, min(1.0, float(confidence)))
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM knowledge_entities WHERE lower(name) = lower(?) AND lower(entity_type) = lower(?) LIMIT 1",
                (clean_name, etype),
            ).fetchone()
            if existing:
                eid = str(existing["id"])
                prev = self._row_to_knowledge_entity(existing)
                merged_aliases = list(dict.fromkeys([*(prev.get("aliases") or []), *(aliases or [])]))
                merged_attrs = {**(prev.get("attributes") or {}), **(attributes or {})}
                new_summary = (summary or "").strip() or str(prev.get("summary") or "")
                self._conn.execute(
                    """
                    UPDATE knowledge_entities
                    SET aliases_json = ?, attributes_json = ?, summary = ?, confidence = ?,
                        mention_count = mention_count + 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(merged_aliases, ensure_ascii=False),
                        json.dumps(merged_attrs, ensure_ascii=False),
                        new_summary[:600],
                        max(conf, float(prev.get("confidence", 0.0))),
                        now,
                        eid,
                    ),
                )
            else:
                eid = str(uuid.uuid4())
                self._conn.execute(
                    """
                    INSERT INTO knowledge_entities (
                        id, name, entity_type, aliases_json, attributes_json, summary,
                        confidence, mention_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        eid,
                        clean_name,
                        etype,
                        json.dumps(list(dict.fromkeys(aliases or [])), ensure_ascii=False),
                        json.dumps(attributes or {}, ensure_ascii=False),
                        (summary or "").strip()[:600],
                        conf,
                        now,
                        now,
                    ),
                )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM knowledge_entities WHERE id = ?", (eid,)).fetchone()
            return self._row_to_knowledge_entity(row) if row else {}

    def add_knowledge_relation(
        self,
        source_name: str,
        relation: str,
        target_name: str,
        *,
        source_type: str = "concept",
        target_type: str = "concept",
        weight: float = 1.0,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rel = (relation or "related_to").strip().lower()[:60]
        if not source_name.strip() or not target_name.strip():
            return {}
        src = self.upsert_knowledge_entity(source_name, entity_type=source_type)
        tgt = self.upsert_knowledge_entity(target_name, entity_type=target_type)
        if not src or not tgt:
            return {}
        now = _now_iso()
        with self._lock:
            existing = self._conn.execute(
                """
                SELECT * FROM knowledge_relations
                WHERE source_id = ? AND lower(relation) = lower(?) AND target_id = ?
                LIMIT 1
                """,
                (src["id"], rel, tgt["id"]),
            ).fetchone()
            if existing:
                rid = str(existing["id"])
                new_weight = min(10.0, float(existing["weight"] or 1.0) + max(0.1, float(weight)))
                self._conn.execute(
                    "UPDATE knowledge_relations SET weight = ?, metadata_json = ?, updated_at = ? WHERE id = ?",
                    (new_weight, json.dumps(metadata or {}, ensure_ascii=False), now, rid),
                )
            else:
                rid = str(uuid.uuid4())
                self._conn.execute(
                    """
                    INSERT INTO knowledge_relations (id, source_id, relation, target_id, weight, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (rid, src["id"], rel, tgt["id"], float(weight), json.dumps(metadata or {}, ensure_ascii=False), now, now),
                )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM knowledge_relations WHERE id = ?", (rid,)).fetchone()
            return {
                **(dict(row) if row else {"id": rid}),
                "source_name": src["name"],
                "target_name": tgt["name"],
            }

    def query_knowledge_graph(self, query: str = "", limit: int = 15) -> dict[str, Any]:
        import re as _re

        lim = max(1, min(60, int(limit)))
        q_clean = (query or "").strip().lower()
        entities: list[dict[str, Any]] = []
        with self._lock:
            if q_clean:
                fts_expr = self._build_fts_query(q_clean)
                if self._fts5_enabled and fts_expr:
                    try:
                        entities = [
                            self._row_to_knowledge_entity(r)
                            for r in self._conn.execute(
                                """
                                SELECT k.* FROM fts_knowledge f
                                JOIN knowledge_entities k ON k.id = f.item_id
                                WHERE fts_knowledge MATCH ?
                                ORDER BY bm25(fts_knowledge), k.mention_count DESC
                                LIMIT ?
                                """,
                                (fts_expr, lim),
                            ).fetchall()
                        ]
                    except sqlite3.Error:
                        entities = []
                if not entities:
                    tokens = [t for t in _re.findall(r"[A-Za-z0-9_\u0621-\u064a]{2,}", q_clean)][:6] or [q_clean]
                    clauses = " OR ".join("(lower(name) LIKE ? OR lower(aliases_json) LIKE ? OR lower(summary) LIKE ?)" for _ in tokens)
                    params: list[Any] = []
                    for tok in tokens:
                        lq = f"%{tok}%"
                        params.extend([lq, lq, lq])
                    params.append(lim)
                    entities = [
                        self._row_to_knowledge_entity(r)
                        for r in self._conn.execute(
                            f"""
                            SELECT * FROM knowledge_entities
                            WHERE {clauses}
                            ORDER BY mention_count DESC, updated_at DESC
                            LIMIT ?
                            """,
                            params,
                        ).fetchall()
                    ]
            else:
                entities = [
                    self._row_to_knowledge_entity(r)
                    for r in self._conn.execute(
                        "SELECT * FROM knowledge_entities ORDER BY mention_count DESC, updated_at DESC LIMIT ?",
                        (lim,),
                    ).fetchall()
                ]
            entity_ids = [e["id"] for e in entities]
            relations: list[dict[str, Any]] = []
            if entity_ids:
                placeholders = ",".join("?" for _ in entity_ids)
                rows = self._conn.execute(
                    f"""
                    SELECT r.*, s.name AS source_name, s.entity_type AS source_type,
                           t.name AS target_name, t.entity_type AS target_type
                    FROM knowledge_relations r
                    JOIN knowledge_entities s ON s.id = r.source_id
                    JOIN knowledge_entities t ON t.id = r.target_id
                    WHERE r.source_id IN ({placeholders}) OR r.target_id IN ({placeholders})
                    ORDER BY r.weight DESC, r.updated_at DESC
                    LIMIT ?
                    """,
                    (*entity_ids, *entity_ids, lim * 2),
                ).fetchall()
                relations = [dict(r) for r in rows]
        return {"entities": entities, "relations": relations}

    # ---------------- Unified Cloud Outbox, Self-Directives, Learned Repos & Daily Study ----------------
    def list_pending_sync(self, limit: int = 100) -> list[dict[str, Any]]:
        lim = max(1, min(500, int(limit)))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM sync_outbox
                WHERE status IN ('pending', 'error')
                ORDER BY created_at ASC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                try:
                    d["payload"] = json.loads(d.get("payload_json") or "{}")
                except Exception:
                    d["payload"] = {}
                out.append(d)
            return out

    def mark_sync_done(self, outbox_ids: list[str]) -> None:
        ids = [str(i).strip() for i in (outbox_ids or []) if str(i).strip()]
        if not ids:
            return
        now = _now_iso()
        with self._lock:
            ph = ",".join("?" for _ in ids)
            self._conn.execute(
                f"UPDATE sync_outbox SET status = 'synced', synced_at = ?, updated_at = ? WHERE id IN ({ph})",
                (now, now, *ids),
            )
            self._conn.commit()

    def mark_sync_error(self, outbox_id: str, error: str) -> None:
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE sync_outbox
                SET status = 'error', attempts = attempts + 1, last_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (str(error or "")[:400], now, str(outbox_id).strip()),
            )
            self._conn.commit()

    def get_sync_stats(self) -> dict[str, Any]:
        dev_id = self.get_device_id()
        with self._lock:
            pending = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM sync_outbox WHERE status IN ('pending', 'error')"
                ).fetchone()[0]
            )
            synced = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM sync_outbox WHERE status = 'synced'"
                ).fetchone()[0]
            )
            last_row = self._conn.execute(
                "SELECT synced_at FROM sync_outbox WHERE status = 'synced' AND synced_at != '' ORDER BY synced_at DESC LIMIT 1"
            ).fetchone()
            last_synced = str(last_row["synced_at"]) if last_row else ""
        return {
            "device_id": dev_id,
            "pending": pending,
            "pending_count": pending,
            "synced_count": synced,
            "last_synced_at": last_synced,
        }

    def add_self_directive(
        self,
        title: str,
        directive_text: str,
        *,
        category: str = "general",
        source_repo: str = "",
        priority: float = 1.0,
        enabled: bool = True,
        enqueue_sync: bool = True,
    ) -> dict[str, Any]:
        clean_title = (title or "").strip()[:160]
        clean_dir = (directive_text or "").strip()[:600]
        if not clean_dir:
            return {}
        now = _now_iso()
        dev_id = self.get_device_id()
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM self_directives WHERE lower(directive) = lower(?) OR (lower(title) = lower(?) AND ? != '') LIMIT 1",
                (clean_dir, clean_title, clean_title),
            ).fetchone()
            if existing:
                did = str(existing["id"])
                self._conn.execute(
                    """
                    UPDATE self_directives
                    SET title = COALESCE(NULLIF(?, ''), title),
                        directive = ?,
                        category = ?,
                        source_repo = COALESCE(NULLIF(?, ''), source_repo),
                        priority = ?,
                        enabled = ?,
                        hit_count = hit_count + 1,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (clean_title, clean_dir, category.strip().lower()[:40], source_repo.strip()[:200], float(priority), 1 if enabled else 0, now, did),
                )
            else:
                did = str(uuid.uuid4())
                self._conn.execute(
                    """
                    INSERT INTO self_directives (
                        id, title, directive, category, source_repo, priority, enabled,
                        device_id, hit_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        did,
                        clean_title or clean_dir[:60],
                        clean_dir,
                        category.strip().lower()[:40],
                        source_repo.strip()[:200],
                        float(priority),
                        1 if enabled else 0,
                        dev_id,
                        now,
                        now,
                    ),
                )
            payload = {
                "id": did,
                "title": clean_title or clean_dir[:60],
                "directive": clean_dir,
                "directive_text": clean_dir,
                "category": category.strip().lower()[:40],
                "source_repo": source_repo.strip()[:200],
                "priority": float(priority),
                "enabled": bool(enabled),
                "device_id": dev_id,
                "updated_at": now,
            }
            if enqueue_sync:
                self._enqueue_sync_locked("self_directive", did, payload)
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM self_directives WHERE id = ?", (did,)).fetchone()
            if not row:
                return payload
            d = dict(row)
            d["enabled"] = bool(d.get("enabled", 1))
            d["directive_text"] = d.get("directive", "")
            return d

    def list_self_directives(self, enabled_only: bool = True, limit: int = 30) -> list[dict[str, Any]]:
        sql = "SELECT * FROM self_directives WHERE 1=1"
        params: list[Any] = []
        if enabled_only:
            sql += " AND enabled = 1"
        sql += " ORDER BY priority DESC, updated_at DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["enabled"] = bool(d.get("enabled", 1))
                d["directive_text"] = d.get("directive", "")
                out.append(d)
            return out

    def upsert_learned_repo(
        self,
        full_name: str,
        url: str = "",
        *,
        description: str = "",
        stars: int = 0,
        language: str = "",
        topics: list[str] | None = None,
        local_path: str = "",
        summary: str = "",
        extracted_skills: list[str] | None = None,
        enqueue_sync: bool = True,
    ) -> dict[str, Any]:
        fn = (full_name or "").strip()[:160]
        if not fn:
            return {}
        now = _now_iso()
        dev_id = self.get_device_id()
        rid = re.sub(r"[^a-zA-Z0-9_.-]+", "_", fn).lower()[:140]
        topics_s = json.dumps([str(t) for t in (topics or [])[:15]], ensure_ascii=False)
        skills_s = json.dumps([str(s) for s in (extracted_skills or [])[:20]], ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO learned_repos (
                    repo_id, full_name, url, description, stars, language,
                    topics_json, local_path, summary, extracted_skills_json,
                    device_id, last_studied_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(repo_id) DO UPDATE SET
                    url = COALESCE(NULLIF(excluded.url, ''), learned_repos.url),
                    description = COALESCE(NULLIF(excluded.description, ''), learned_repos.description),
                    stars = CASE WHEN excluded.stars > learned_repos.stars THEN excluded.stars ELSE learned_repos.stars END,
                    language = COALESCE(NULLIF(excluded.language, ''), learned_repos.language),
                    topics_json = excluded.topics_json,
                    local_path = COALESCE(NULLIF(excluded.local_path, ''), learned_repos.local_path),
                    summary = COALESCE(NULLIF(excluded.summary, ''), learned_repos.summary),
                    extracted_skills_json = excluded.extracted_skills_json,
                    last_studied_at = excluded.last_studied_at,
                    updated_at = excluded.updated_at
                """,
                (
                    rid,
                    fn,
                    url.strip()[:400],
                    description.strip()[:600],
                    int(stars or 0),
                    language.strip()[:40],
                    topics_s,
                    local_path.strip()[:500],
                    summary.strip()[:1500],
                    skills_s,
                    dev_id,
                    now,
                    now,
                ),
            )
            if enqueue_sync:
                self._enqueue_sync_locked(
                    "learned_repo",
                    rid,
                    {
                        "repo_id": rid,
                        "full_name": fn,
                        "url": url.strip()[:400],
                        "description": description.strip()[:600],
                        "stars": int(stars or 0),
                        "language": language.strip()[:40],
                        "topics": topics or [],
                        "local_path": local_path.strip()[:500],
                        "summary": summary.strip()[:1500],
                        "extracted_skills": extracted_skills or [],
                        "device_id": dev_id,
                        "last_studied_at": now,
                        "updated_at": now,
                    },
                )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM learned_repos WHERE repo_id = ?", (rid,)).fetchone()
            if not row:
                return {}
            d = dict(row)
            try:
                d["topics"] = json.loads(d.pop("topics_json", "[]") or "[]")
            except Exception:
                d["topics"] = []
            try:
                d["extracted_skills"] = json.loads(d.pop("extracted_skills_json", "[]") or "[]")
            except Exception:
                d["extracted_skills"] = []
            return d

    def list_learned_repos(self, limit: int = 50) -> list[dict[str, Any]]:
        lim = max(1, min(200, int(limit)))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM learned_repos ORDER BY last_studied_at DESC LIMIT ?", (lim,)
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                try:
                    d["topics"] = json.loads(d.pop("topics_json", "[]") or "[]")
                except Exception:
                    d["topics"] = []
                try:
                    d["extracted_skills"] = json.loads(d.pop("extracted_skills_json", "[]") or "[]")
                except Exception:
                    d["extracted_skills"] = []
                out.append(d)
            return out

    def get_or_create_daily_study_session(
        self, study_date: str | None = None, *, target_seconds: float = 3600.0
    ) -> dict[str, Any]:
        sdate = (study_date or _today_str()).strip()
        target = max(3600.0, float(target_seconds or 3600.0))
        now = _now_iso()
        dev_id = self.get_device_id()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM self_learning_sessions WHERE study_date = ? LIMIT 1", (sdate,)
            ).fetchone()
            if row:
                d = dict(row)
                if float(d.get("target_seconds") or 0.0) < target:
                    self._conn.execute(
                        "UPDATE self_learning_sessions SET target_seconds = ?, updated_at = ? WHERE id = ?",
                        (target, now, d["id"]),
                    )
                    self._conn.commit()
                    d["target_seconds"] = target
                return d
            sid = str(uuid.uuid4())
            self._conn.execute(
                """
                INSERT INTO self_learning_sessions (
                    id, study_date, device_id, status, topic, active_seconds, target_seconds,
                    cycles_count, repos_learned, skills_added, directives_added,
                    last_summary, started_at, updated_at
                ) VALUES (?, ?, ?, 'idle', '', 0.0, ?, 0, 0, 0, 0, '', ?, ?)
                """,
                (sid, sdate, dev_id, target, now, now),
            )
            self._conn.commit()
            return dict(
                self._conn.execute("SELECT * FROM self_learning_sessions WHERE id = ?", (sid,)).fetchone()
            )

    def update_daily_study_session(
        self,
        session_id: str,
        *,
        active_seconds_delta: float = 0.0,
        topic: str | None = None,
        status: str | None = None,
        cycles_delta: int = 0,
        repos_delta: int = 0,
        skills_delta: int = 0,
        directives_delta: int = 0,
        last_summary: str | None = None,
    ) -> dict[str, Any]:
        now = _now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM self_learning_sessions WHERE id = ? LIMIT 1", (session_id,)
            ).fetchone()
            if not row:
                return {}
            cur = dict(row)
            new_sec = max(0.0, float(cur.get("active_seconds") or 0.0) + max(0.0, float(active_seconds_delta)))
            new_topic = topic.strip()[:160] if topic is not None else cur.get("topic", "")
            new_status = status.strip()[:40] if status is not None else cur.get("status", "idle")
            new_cycles = int(cur.get("cycles_count") or 0) + max(0, int(cycles_delta))
            new_repos = int(cur.get("repos_learned") or 0) + max(0, int(repos_delta))
            new_skills = int(cur.get("skills_added") or 0) + max(0, int(skills_delta))
            new_dirs = int(cur.get("directives_added") or 0) + max(0, int(directives_delta))
            new_sum = last_summary.strip()[:1000] if last_summary is not None else cur.get("last_summary", "")
            self._conn.execute(
                """
                UPDATE self_learning_sessions
                SET active_seconds = ?, topic = ?, status = ?, cycles_count = ?,
                    repos_learned = ?, skills_added = ?, directives_added = ?,
                    last_summary = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_sec, new_topic, new_status, new_cycles, new_repos, new_skills, new_dirs, new_sum, now, session_id),
            )
            self._enqueue_sync_locked(
                "learning_session",
                session_id,
                {
                    "id": session_id,
                    "study_date": cur.get("study_date", _today_str()),
                    "device_id": cur.get("device_id") or self.get_device_id(),
                    "status": new_status,
                    "topic": new_topic,
                    "active_seconds": round(new_sec, 1),
                    "target_seconds": float(cur.get("target_seconds") or 3600.0),
                    "cycles_count": new_cycles,
                    "repos_learned": new_repos,
                    "skills_added": new_skills,
                    "directives_added": new_dirs,
                    "last_summary": new_sum,
                    "updated_at": now,
                },
            )
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM self_learning_sessions WHERE id = ?", (session_id,)).fetchone()
            return dict(updated) if updated else {}

    def list_study_sessions(self, limit: int = 14) -> list[dict[str, Any]]:
        lim = max(1, min(60, int(limit)))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM self_learning_sessions ORDER BY study_date DESC LIMIT ?", (lim,)
            ).fetchall()
            return [dict(r) for r in rows]

    def export_sync_snapshot(self, limit: int = 100) -> dict[str, Any]:
        """Builds a portable snapshot of this instance's knowledge, directives, skills, repos & user profile."""
        return {
            "device_id": self.get_device_id(),
            "exported_at": _now_iso(),
            "user_preferences": self.list_user_preferences(limit=limit),
            "learned_skills": self.list_learned_skills(limit=limit),
            "self_directives": self.list_self_directives(enabled_only=False, limit=limit),
            "learned_repos": self.list_learned_repos(limit=limit),
            "study_sessions": self.list_study_sessions(limit=14),
            "execution_reflections": self.list_execution_reflections(limit=50),
            "license_codes": self.list_license_codes(include_codes=True),
        }

    def apply_remote_snapshot(self, snapshot: dict[str, Any]) -> dict[str, int]:
        """Merges shared learnings, directives, repos & skills from another Soony instance cleanly without overwriting newer local rows."""
        if not isinstance(snapshot, dict):
            return {"applied": 0}
        local_dev = self.get_device_id()
        applied = 0
        if snapshot.get("device_id") == local_dev:
            return {"applied": 0}

        for sd in snapshot.get("self_directives") or []:
            if not isinstance(sd, dict):
                continue
            txt = str(sd.get("directive") or sd.get("directive_text") or "").strip()
            if txt:
                self.add_self_directive(
                    str(sd.get("title") or txt[:60]),
                    txt,
                    category=str(sd.get("category") or "shared"),
                    source_repo=str(sd.get("source_repo") or ""),
                    priority=float(sd.get("priority") or 1.0),
                    enabled=bool(sd.get("enabled", True)),
                    enqueue_sync=False,
                )
                applied += 1

        for lr in snapshot.get("learned_repos") or []:
            if not isinstance(lr, dict):
                continue
            fn = str(lr.get("full_name") or "").strip()
            if fn:
                self.upsert_learned_repo(
                    fn,
                    str(lr.get("url") or ""),
                    description=str(lr.get("description") or ""),
                    stars=int(lr.get("stars") or 0),
                    language=str(lr.get("language") or ""),
                    topics=lr.get("topics") or [],
                    summary=str(lr.get("summary") or ""),
                    extracted_skills=lr.get("extracted_skills") or [],
                    enqueue_sync=False,
                )
                applied += 1

        for sk in snapshot.get("learned_skills") or []:
            if not isinstance(sk, dict):
                continue
            sid = str(sk.get("skill_id") or "").strip()
            if sid and not self.get_learned_skill(sid):
                self.save_learned_skill(
                    sid,
                    str(sk.get("name") or sid),
                    description=str(sk.get("description") or ""),
                    kind=str(sk.get("kind") or "workflow"),
                    trigger_patterns=sk.get("trigger_patterns") or [],
                    definition=sk.get("definition") or {},
                    safety_level=str(sk.get("safety_level") or "confirm"),
                )
                applied += 1

        for pref in snapshot.get("user_preferences") or []:
            if not isinstance(pref, dict):
                continue
            pk = str(pref.get("pref_key") or "").strip()
            pv = str(pref.get("pref_value") or "").strip()
            if pk and pv and not self.get_user_preference(pk):
                self.upsert_user_preference(
                    pk,
                    pv,
                    category=str(pref.get("category") or "general"),
                    source="remote_sync",
                    confidence=float(pref.get("confidence") or 0.8),
                )
                applied += 1

        lic_rows = snapshot.get("license_codes") or []
        if lic_rows:
            self.ensure_license_codes_seeded()
            now = _now_iso()
            with self._lock:
                for lc in lic_rows:
                    if not isinstance(lc, dict):
                        continue
                    code_s = re.sub(r"[^A-Z0-9]", "", str(lc.get("code") or "").upper())
                    if len(code_s) != 8 or code_s not in _NEW_COHORT_SET:
                        continue
                    rem_status = str(lc.get("status") or "unused").strip().lower()
                    rem_ip = str(lc.get("bound_ip") or "").strip()
                    rem_dev = str(lc.get("bound_device_id") or "").strip()
                    if rem_status == "unused" and not rem_ip:
                        continue
                    cur_row = self._conn.execute(
                        "SELECT batch_index, tier, status, bound_ip FROM license_codes WHERE code = ?",
                        (code_s,),
                    ).fetchone()
                    if not cur_row:
                        continue
                    b_idx = int(cur_row["batch_index"] or lc.get("batch_index") or 0)
                    rem_tier = str(cur_row["tier"] or self.license_tier_for_index(b_idx)).strip() or "standard"
                    c_hash = license_code_hash(code_s)
                    if str(cur_row["status"] or "unused") == "unused" or (not cur_row["bound_ip"] and rem_ip):
                        self._conn.execute(
                            """
                            UPDATE license_codes
                            SET tier = COALESCE(NULLIF(tier, ''), ?),
                                code_hash = COALESCE(NULLIF(code_hash, ''), ?),
                                status = ?, bound_ip = ?, bound_device_id = ?,
                                failed_attempts = MAX(failed_attempts, ?),
                                last_failed_ip = COALESCE(NULLIF(?, ''), last_failed_ip),
                                activated_at = COALESCE(NULLIF(?, ''), activated_at),
                                locked_at = COALESCE(NULLIF(?, ''), locked_at),
                                updated_at = ?
                            WHERE code = ?
                            """,
                            (
                                rem_tier,
                                c_hash,
                                rem_status,
                                rem_ip,
                                rem_dev,
                                int(lc.get("failed_attempts") or 0),
                                str(lc.get("last_failed_ip") or ""),
                                str(lc.get("activated_at") or ""),
                                str(lc.get("locked_at") or ""),
                                str(lc.get("updated_at") or now),
                                code_s,
                            ),
                        )
                        applied += 1
                self._conn.commit()

        return {"applied": applied}

    # ---------------- App Meta, License Enforcement (100 Codes / 1-IP Lock + Admin Session) & Religious Seeding ----------------
    def _get_app_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = ? LIMIT 1",
                (key.strip(),),
            ).fetchone()
            return str(row["meta_value"]) if row and row["meta_value"] is not None else default

    def _set_app_meta(self, key: str, value: str) -> None:
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, ?, ?)",
                (key.strip(), str(value), now),
            )
            self._conn.commit()

    def get_local_primary_ip(self) -> str:
        return get_local_primary_ip()

    def is_license_cloud_purge_pending(self) -> bool:
        return self._get_app_meta("license_cloud_purge_pending", "false").strip().lower() in {"1", "true", "yes"}

    def clear_license_cloud_purge_pending(self) -> None:
        self._set_app_meta("license_cloud_purge_pending", "false")

    def ensure_license_codes_seeded(self, count: int = LICENSE_TOTAL_CODES) -> int:
        target = max(LICENSE_TOTAL_CODES, min(100, int(count)))
        now = _now_iso()
        with self._lock:
            ver_row = self._conn.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = 'license_cohort_version' LIMIT 1"
            ).fetchone()
            cur_cohort_ver = str(ver_row["meta_value"] or "").strip() if ver_row else ""
            existing_rows = self._conn.execute(
                "SELECT code, batch_index, tier, code_hash FROM license_codes"
            ).fetchall()
            existing_codes = {str(r["code"] or "").strip().upper() for r in existing_rows}
            has_legacy_or_foreign = bool(existing_codes - _NEW_COHORT_SET)
            cohort_mismatch = cur_cohort_ver != LICENSE_COHORT_VERSION

            if cohort_mismatch or has_legacy_or_foreign:
                self._conn.execute("DELETE FROM license_codes")

                act_row = self._conn.execute(
                    "SELECT meta_value FROM app_meta WHERE meta_key = 'license_activated_code' LIMIT 1"
                ).fetchone()
                raw_act = str(act_row["meta_value"] or "").strip() if act_row else ""
                norm_act = re.sub(r"[^A-Z0-9]", "", raw_act.upper())
                if raw_act and norm_act not in _NEW_COHORT_SET:
                    for mk in (
                        "license_activated_code",
                        "license_bound_ip",
                        "license_device_fingerprint",
                        "license_activated_version",
                    ):
                        self._conn.execute(
                            "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, '', ?)",
                            (mk, now),
                        )

                outbox_rows = self._conn.execute(
                    "SELECT id, entity_type, entity_id, payload_json FROM sync_outbox "
                    "WHERE entity_type IN ('license_code', 'license_violation') AND status IN ('pending', 'error')"
                ).fetchall()
                stale_outbox_ids: list[str] = []
                for ob in outbox_rows:
                    ob_code = ""
                    try:
                        pl = json.loads(ob["payload_json"] or "{}")
                        if isinstance(pl, dict):
                            ob_code = str(pl.get("code") or "").strip().upper()
                    except Exception:
                        ob_code = ""
                    if not ob_code and str(ob["entity_type"]) == "license_code":
                        ob_code = str(ob["entity_id"] or "").strip().upper()
                    ob_norm = re.sub(r"[^A-Z0-9]", "", ob_code)
                    if ob_norm not in _NEW_COHORT_SET:
                        stale_outbox_ids.append(str(ob["id"]))
                for i in range(0, len(stale_outbox_ids), 400):
                    chunk = stale_outbox_ids[i : i + 400]
                    ph = ",".join("?" for _ in chunk)
                    self._conn.execute(f"DELETE FROM sync_outbox WHERE id IN ({ph})", chunk)

                for mk, mv in (
                    ("license_cloud_purge_pending", "true"),
                    ("license_cohort_version", LICENSE_COHORT_VERSION),
                ):
                    self._conn.execute(
                        "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, ?, ?)",
                        (mk, mv, now),
                    )
                existing_rows = []
                existing_codes = set()
            else:
                act_row = self._conn.execute(
                    "SELECT meta_value FROM app_meta WHERE meta_key = 'license_activated_code' LIMIT 1"
                ).fetchone()
                raw_act = str(act_row["meta_value"] or "").strip() if act_row else ""
                norm_act = re.sub(r"[^A-Z0-9]", "", raw_act.upper())
                if raw_act and norm_act not in _NEW_COHORT_SET:
                    for mk in (
                        "license_activated_code",
                        "license_bound_ip",
                        "license_device_fingerprint",
                        "license_activated_version",
                    ):
                        self._conn.execute(
                            "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, '', ?)",
                            (mk, now),
                        )

            existing_idx: set[int] = set()
            missing_meta: list[tuple[int, str, str, str]] = []
            code_to_idx = {c: i for i, c in enumerate(_NEW_COHORT_CODES, start=1)}
            for r in existing_rows:
                c_val = str(r["code"])
                b_val = r["batch_index"]
                want_idx = code_to_idx.get(c_val, int(b_val or 0))
                if want_idx:
                    existing_idx.add(want_idx)
                want_tier = self.license_tier_for_index(want_idx)
                want_hash = license_code_hash(c_val)
                if (
                    int(b_val or 0) != want_idx
                    or str(r["tier"] or "") != want_tier
                    or not str(r["code_hash"] or "")
                ):
                    missing_meta.append((want_idx, want_tier, want_hash, c_val))
            for want_idx, want_tier, want_hash, c_val in missing_meta:
                self._conn.execute(
                    "UPDATE license_codes SET batch_index = ?, tier = ?, code_hash = ? WHERE code = ?",
                    (want_idx, want_tier, want_hash, c_val),
                )
            if len(existing_codes) >= target and not cohort_mismatch and not has_legacy_or_foreign:
                if missing_meta:
                    self._conn.commit()
                return 0

            cohort_codes = _NEW_COHORT_CODES if target == len(_NEW_COHORT_CODES) else _generate_cohort_codes(target)
            inserted = 0
            for idx, cand in enumerate(cohort_codes, start=1):
                if cand in existing_codes or idx in existing_idx:
                    continue
                tier = self.license_tier_for_index(idx)
                c_hash = license_code_hash(cand)
                cur = self._conn.execute(
                    """
                    INSERT OR IGNORE INTO license_codes (
                        code, batch_index, tier, code_hash, status, bound_ip, bound_device_id,
                        failed_attempts, last_failed_ip, activated_at, locked_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'unused', '', '', 0, '', '', '', ?)
                    """,
                    (cand, idx, tier, c_hash, now),
                )
                if cur.rowcount:
                    inserted += int(cur.rowcount)
            self._conn.commit()
            return inserted

    @staticmethod
    def license_tier_for_index(batch_index: int | None) -> str:
        return "cloud_online" if int(batch_index or 0) > LICENSE_STANDARD_CODES else "standard"

    @staticmethod
    def is_admin_license_code(code: str) -> bool:
        return is_admin_license_code(code)

    def _clear_admin_session_locked(self, reason: str = "manual") -> None:
        now = _now_iso()
        clean_reason = (reason or "manual").strip()[:64] or "manual"
        for mk, mv in (
            ("license_admin_active", "false"),
            ("license_admin_last_order_ts", ""),
            ("license_admin_started_at", ""),
            ("license_admin_expired_reason", clean_reason),
        ):
            self._conn.execute(
                "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, ?, ?)",
                (mk, mv, now),
            )
        self._conn.commit()

    def enforce_admin_idle_expiry(
        self, now_ts: float | None = None, timeout_sec: int = ADMIN_IDLE_TIMEOUT_SEC
    ) -> bool:
        """Clear active admin session when idle >= timeout_sec without real user orders."""
        cur_ts = float(time.time() if now_ts is None else now_ts)
        timeout = max(0, int(timeout_sec))
        with self._lock:
            row = self._conn.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = 'license_admin_active' LIMIT 1"
            ).fetchone()
            is_active = bool(row and str(row["meta_value"] or "").strip().lower() in {"1", "true", "yes"})
            if not is_active:
                return False
            ts_row = self._conn.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = 'license_admin_last_order_ts' LIMIT 1"
            ).fetchone()
            raw_ts = str(ts_row["meta_value"] or "").strip() if ts_row else ""
            try:
                last_ts = float(raw_ts)
                if not math.isfinite(last_ts):
                    raise ValueError("non-finite")
            except (TypeError, ValueError):
                self._clear_admin_session_locked(reason="idle_1h")
                return True
            if (cur_ts - last_ts) >= timeout:
                self._clear_admin_session_locked(reason="idle_1h")
                return True
            return False

    def is_admin_session_active(self, now_ts: float | None = None) -> bool:
        self.enforce_admin_idle_expiry(now_ts=now_ts)
        return self._get_app_meta("license_admin_active", "false").strip().lower() in {"1", "true", "yes"}

    def touch_admin_order_activity(self, now_ts: float | None = None) -> bool:
        """Update last user-command timestamp for active admin sessions (never on status checks)."""
        cur_ts = float(time.time() if now_ts is None else now_ts)
        with self._lock:
            if self.enforce_admin_idle_expiry(now_ts=cur_ts):
                return False
            row = self._conn.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = 'license_admin_active' LIMIT 1"
            ).fetchone()
            if not (row and str(row["meta_value"] or "").strip().lower() in {"1", "true", "yes"}):
                return False
            now = _now_iso()
            self._conn.execute(
                "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) "
                "VALUES ('license_admin_last_order_ts', ?, ?)",
                (f"{cur_ts:.6f}", now),
            )
            self._conn.commit()
            return True

    def clear_admin_session(self, reason: str = "manual") -> dict[str, Any]:
        """Clear admin session while preserving prior client activation/lock state."""
        with self._lock:
            self._clear_admin_session_locked(reason=reason)
        return self.get_license_status()

    def list_license_codes(self, include_codes: bool = True) -> list[dict[str, Any]]:
        self.ensure_license_codes_seeded()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM license_codes ORDER BY COALESCE(batch_index, 999) ASC, code ASC"
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["tier"] = self.license_tier_for_index(d.get("batch_index"))
                if not include_codes and len(str(d.get("code") or "")) >= 4:
                    c = str(d["code"])
                    d["code_masked"] = f"{c[:2]}****{c[-2:]}"
                    d["code"] = d["code_masked"]
                out.append(d)
            return out

    def is_app_locked(self, now_ts: float | None = None) -> bool:
        self.enforce_admin_idle_expiry(now_ts=now_ts)
        if self.is_admin_session_active(now_ts=now_ts):
            return False
        return self._get_app_meta("license_app_locked", "false").strip().lower() in {"1", "true", "yes"}

    def get_license_status(
        self,
        current_version: str = "1.4.18",
        client_ip: str | None = None,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        self.ensure_license_codes_seeded()
        cur_ts = float(time.time() if now_ts is None else now_ts)
        self.enforce_admin_idle_expiry(now_ts=cur_ts)
        admin_active = self.is_admin_session_active(now_ts=cur_ts)
        cur_ip = (client_ip or "").strip() or self.get_local_primary_ip()
        cur_fp = get_device_fingerprint()
        activated_code = self._get_app_meta("license_activated_code", "").strip()
        bound_ip = self._get_app_meta("license_bound_ip", "").strip()
        stored_fp = self._get_app_meta("license_device_fingerprint", "").strip()
        activated_version = self._get_app_meta("license_activated_version", "").strip()
        admin_expired_reason = self._get_app_meta("license_admin_expired_reason", "").strip()
        admin_started_at = self._get_app_meta("license_admin_started_at", "").strip()
        raw_last_order_ts = self._get_app_meta("license_admin_last_order_ts", "").strip()
        raw_app_locked = self._get_app_meta("license_app_locked", "false").strip().lower() in {"1", "true", "yes"}
        try:
            mismatch_attempts = int(self._get_app_meta("license_mismatch_attempts", "0") or 0)
        except Exception:
            mismatch_attempts = 0

        with self._lock:
            total_codes = int(self._conn.execute("SELECT COUNT(*) FROM license_codes").fetchone()[0])

        if admin_active:
            try:
                last_order_ts = float(raw_last_order_ts)
                elapsed = max(0.0, cur_ts - last_order_ts)
                admin_remaining_sec = min(
                    ADMIN_IDLE_TIMEOUT_SEC,
                    max(0, int(math.ceil(ADMIN_IDLE_TIMEOUT_SEC - elapsed))),
                )
            except (TypeError, ValueError):
                admin_remaining_sec = ADMIN_IDLE_TIMEOUT_SEC
            return {
                "total_codes": total_codes,
                "standard_codes": LICENSE_STANDARD_CODES,
                "online_codes": LICENSE_ONLINE_CODES,
                "cohort_version": LICENSE_COHORT_VERSION,
                "activated": True,
                "activated_code": "ADMIN",
                "activated_tier": "admin",
                "bound_ip": "",
                "current_ip": cur_ip,
                "device_fingerprint": cur_fp,
                "needs_activation": False,
                "app_locked": False,
                "mismatch_attempts": mismatch_attempts,
                "activated_version": str(current_version),
                "version": str(current_version),
                "admin_active": True,
                "admin_remaining_sec": admin_remaining_sec,
                "admin_idle_timeout_sec": ADMIN_IDLE_TIMEOUT_SEC,
                "admin_started_at": admin_started_at,
                "admin_expired_reason": "",
            }

        activated_tier = ""
        code_exists = False
        with self._lock:
            if activated_code:
                row = self._conn.execute(
                    "SELECT batch_index, tier FROM license_codes WHERE code = ? LIMIT 1",
                    (activated_code,),
                ).fetchone()
                if row:
                    code_exists = True
                    activated_tier = str(row["tier"] or self.license_tier_for_index(row["batch_index"]))

        fp_matches = stored_fp == "" or stored_fp == cur_fp
        activated = (
            bool(activated_code)
            and code_exists
            and (not raw_app_locked)
            and (bound_ip == "" or bound_ip == cur_ip)
            and fp_matches
        )
        # Activation persists across restarts/upgrades: refresh stored version & backfill fingerprint silently.
        if activated and activated_version != str(current_version):
            self._set_app_meta("license_activated_version", str(current_version))
            activated_version = str(current_version)
        if activated and stored_fp == "":
            self._set_app_meta("license_device_fingerprint", cur_fp)
        return {
            "total_codes": total_codes,
            "standard_codes": LICENSE_STANDARD_CODES,
            "online_codes": LICENSE_ONLINE_CODES,
            "cohort_version": LICENSE_COHORT_VERSION,
            "activated": activated,
            "activated_code": activated_code if code_exists else "",
            "activated_tier": activated_tier,
            "bound_ip": bound_ip if code_exists else "",
            "current_ip": cur_ip,
            "device_fingerprint": cur_fp,
            "needs_activation": (not activated) or raw_app_locked,
            "app_locked": raw_app_locked,
            "mismatch_attempts": mismatch_attempts,
            "activated_version": activated_version,
            "version": str(current_version),
            "admin_active": False,
            "admin_remaining_sec": 0,
            "admin_idle_timeout_sec": ADMIN_IDLE_TIMEOUT_SEC,
            "admin_started_at": "",
            "admin_expired_reason": admin_expired_reason,
        }

    def reset_license_test_state(self, *, clear_all_bindings: bool = False) -> dict[str, Any]:
        now = _now_iso()
        with self._lock:
            for k, v in (
                ("license_activated_code", ""),
                ("license_bound_ip", ""),
                ("license_device_fingerprint", ""),
                ("license_activated_version", ""),
                ("license_app_locked", "false"),
                ("license_mismatch_attempts", "0"),
                ("license_admin_active", "false"),
                ("license_admin_last_order_ts", ""),
                ("license_admin_started_at", ""),
                ("license_admin_expired_reason", ""),
            ):
                self._conn.execute(
                    "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, ?, ?)",
                    (k, v, now),
                )
            if clear_all_bindings:
                self._conn.execute(
                    """
                    UPDATE license_codes
                    SET status = 'unused', bound_ip = '', bound_device_id = '',
                        failed_attempts = 0, last_failed_ip = '', activated_at = '',
                        locked_at = '', updated_at = ?
                    """,
                    (now,),
                )
            self._conn.commit()
        return self.get_license_status()

    def activate_license_code(
        self,
        code: str,
        client_ip: str | None = None,
        current_version: str = "1.4.18",
        *,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        self.ensure_license_codes_seeded()
        raw_code = (code or "").strip() if isinstance(code, str) else str(code or "").strip()
        if is_admin_license_code(raw_code):
            cur_ts = float(time.time() if now_ts is None else now_ts)
            now_iso = _now_iso()
            with self._lock:
                for mk, mv in (
                    ("license_admin_active", "true"),
                    ("license_admin_last_order_ts", f"{cur_ts:.6f}"),
                    ("license_admin_started_at", now_iso),
                    ("license_admin_expired_reason", ""),
                ):
                    self._conn.execute(
                        "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, ?, ?)",
                        (mk, mv, now_iso),
                    )
                self._conn.commit()
            return {
                "ok": True,
                "activated": True,
                "admin_active": True,
                "admin_idle_timeout_sec": ADMIN_IDLE_TIMEOUT_SEC,
                "admin_remaining_sec": ADMIN_IDLE_TIMEOUT_SEC,
                "tier": "admin",
                "activated_tier": "admin",
                "code": "ADMIN",
                "locked": False,
                "app_locked": False,
                "attempt": 0,
                "version": str(current_version),
                "message": "تم تفعيل وضع الأدمن المؤقت بنجاح (يُمسح تلقائياً بعد ساعة خمول بدون أوامر).",
            }

        norm_code = re.sub(r"[^A-Z0-9]", "", raw_code.upper())
        cur_ip = (client_ip or "").strip() or self.get_local_primary_ip()
        dev_id = self.get_device_id()
        cur_fp = get_device_fingerprint()
        try:
            cur_attempts = int(self._get_app_meta("license_mismatch_attempts", "0") or 0)
        except Exception:
            cur_attempts = 0

        if self.is_app_locked():
            return {
                "ok": False,
                "activated": False,
                "locked": True,
                "app_locked": True,
                "attempt": max(3, cur_attempts),
                "whatsapp": "@mo7amed3dl",
                "error_code": "app_locked_violation",
                "message": _LICENSE_LOCK_MSG,
            }

        if not re.fullmatch(r"[A-Z0-9]{8}", norm_code):
            return {
                "ok": False,
                "activated": False,
                "locked": False,
                "app_locked": False,
                "attempt": cur_attempts,
                "error_code": "invalid_format",
                "message": "صيغة الكود غير صحيحة — أدخل 8 حروف وأرقام إنجليزية فقط.",
            }

        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM license_codes WHERE code = ? LIMIT 1",
                (norm_code,),
            ).fetchone()
            if not row:
                return {
                    "ok": False,
                    "activated": False,
                    "locked": False,
                    "app_locked": False,
                    "attempt": cur_attempts,
                    "error_code": "unknown_code",
                    "message": "كود التفعيل غير مسجل في قائمة الـ 100 كود المصرح بها.",
                }
            rec_pre = dict(row)
            tier_pre = self.license_tier_for_index(rec_pre.get("batch_index"))

        # Online binding lookup for cloud_online codes outside DB lock to avoid blocking SQLite.
        remote_binding: dict[str, Any] | None = None
        if tier_pre == "cloud_online":
            try:
                from storage.cloud_sync import remote_license_binding_lookup
                remote_binding = remote_license_binding_lookup(norm_code)
            except Exception:
                remote_binding = None

        now = _now_iso()
        push_payload: dict[str, Any] | None = None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM license_codes WHERE code = ? LIMIT 1",
                (norm_code,),
            ).fetchone()
            if not row:
                return {
                    "ok": False,
                    "activated": False,
                    "locked": False,
                    "app_locked": False,
                    "attempt": cur_attempts,
                    "error_code": "unknown_code",
                    "message": "كود التفعيل غير مسجل في قائمة الـ 100 كود المصرح بها.",
                }

            rec = dict(row)
            st = str(rec.get("status") or "unused").lower()
            existing_ip = str(rec.get("bound_ip") or "").strip()
            existing_dev = str(rec.get("bound_device_id") or "").strip()
            tier = self.license_tier_for_index(rec.get("batch_index"))
            c_hash = str(rec.get("code_hash") or "") or license_code_hash(norm_code)

            if remote_binding and (
                str(remote_binding.get("bound_ip") or "").strip()
                or str(remote_binding.get("bound_device_id") or "").strip()
            ):
                rem_ip = str(remote_binding.get("bound_ip") or "").strip()
                rem_dev = str(remote_binding.get("bound_device_id") or "").strip()
                rem_act = str(remote_binding.get("activated_at") or now)
                if st == "unused" or rem_ip != existing_ip or (rem_dev and rem_dev != existing_dev):
                    st = "bound"
                    existing_ip = rem_ip or existing_ip
                    existing_dev = rem_dev or existing_dev
                    self._conn.execute(
                        "UPDATE license_codes SET status='bound', bound_ip=?, bound_device_id=?, activated_at=?, updated_at=? WHERE code=?",
                        (existing_ip, existing_dev, rem_act, now, norm_code),
                    )

            stored_fp_row = self._conn.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = 'license_device_fingerprint' LIMIT 1"
            ).fetchone()
            stored_code_row = self._conn.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = 'license_activated_code' LIMIT 1"
            ).fetchone()
            stored_fp = str(stored_fp_row["meta_value"] or "").strip() if stored_fp_row else ""
            stored_act_code = str(stored_code_row["meta_value"] or "").strip() if stored_code_row else ""
            fp_ok = not (stored_fp and stored_fp != cur_fp and stored_act_code == norm_code)

            if st == "unused" or (
                st == "bound"
                and existing_ip == cur_ip
                and existing_dev in {"", dev_id}
                and fp_ok
            ):
                activated_at_val = str(rec.get("activated_at") or "") or now
                self._conn.execute(
                    """
                    UPDATE license_codes
                    SET status = 'bound', tier = ?, code_hash = ?, bound_ip = ?, bound_device_id = ?,
                        activated_at = COALESCE(NULLIF(activated_at, ''), ?),
                        updated_at = ?
                    WHERE code = ?
                    """,
                    (tier, c_hash, cur_ip, dev_id, activated_at_val, now, norm_code),
                )
                for mk, mv in (
                    ("license_activated_code", norm_code),
                    ("license_bound_ip", cur_ip),
                    ("license_device_fingerprint", cur_fp),
                    ("license_activated_version", str(current_version)),
                    ("license_app_locked", "false"),
                    ("license_mismatch_attempts", "0"),
                ):
                    self._conn.execute(
                        "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, ?, ?)",
                        (mk, mv, now),
                    )
                push_payload = {
                    "code": norm_code,
                    "code_hash": c_hash,
                    "batch_index": int(rec.get("batch_index") or 0),
                    "status": "bound",
                    "tier": tier,
                    "bound_ip": cur_ip,
                    "bound_device_id": dev_id,
                    "device_id": dev_id,
                    "activated_at": activated_at_val,
                    "updated_at": now,
                }
                self._enqueue_sync_locked("license_code", norm_code, push_payload)
                self._conn.commit()
            else:
                # Bound to a DIFFERENT IP/device -> 3-strike safe app-only lock
                attempt = cur_attempts + 1
                lock_now = attempt >= 3
                keep_row_status = st if st != "unused" else "bound"
                self._conn.execute(
                    """
                    UPDATE license_codes
                    SET status = ?, failed_attempts = failed_attempts + 1,
                        last_failed_ip = ?,
                        locked_at = CASE WHEN ? THEN ? ELSE locked_at END,
                        updated_at = ?
                    WHERE code = ?
                    """,
                    (keep_row_status, cur_ip, 1 if lock_now else 0, now, now, norm_code),
                )
                self._conn.execute(
                    "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES ('license_mismatch_attempts', ?, ?)",
                    (str(attempt), now),
                )
                if lock_now:
                    self._conn.execute(
                        "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES ('license_app_locked', 'true', ?)",
                        (now,),
                    )
                viol_id = str(uuid.uuid4())
                self._enqueue_sync_locked(
                    "license_violation",
                    viol_id,
                    {
                        "id": viol_id,
                        "code": norm_code,
                        "code_hash": c_hash,
                        "tier": tier,
                        "expected_ip": existing_ip,
                        "attempted_ip": cur_ip,
                        "device_id": dev_id,
                        "attempt_number": attempt,
                        "status": "locked" if lock_now else "warning",
                        "created_at": now,
                    },
                )
                self._conn.commit()
                push_payload = None

        if push_payload is not None:
            if tier == "cloud_online":
                try:
                    from storage.cloud_sync import remote_license_binding_push
                    remote_license_binding_push(push_payload)
                except Exception:
                    pass
            return {
                "ok": True,
                "activated": True,
                "locked": False,
                "app_locked": False,
                "attempt": 0,
                "code": norm_code,
                "code_hash": c_hash,
                "tier": tier,
                "bound_ip": cur_ip,
                "version": str(current_version),
                "message": "تم تفعيل النسخة بنجاح على هذا الجهاز!",
            }

        if attempt == 1:
            return {
                "ok": False,
                "activated": False,
                "locked": False,
                "app_locked": False,
                "attempt": 1,
                "error_code": "ip_mismatch",
                "message": _LICENSE_MSG_1,
            }
        if attempt == 2:
            return {
                "ok": False,
                "activated": False,
                "locked": False,
                "app_locked": False,
                "attempt": 2,
                "whatsapp": "@mo7amed3dl",
                "error_code": "contact_author",
                "message": _LICENSE_MSG_2,
            }
        return {
            "ok": False,
            "activated": False,
            "locked": True,
            "app_locked": True,
            "attempt": attempt,
            "whatsapp": "@mo7amed3dl",
            "error_code": "app_locked_violation",
            "message": _LICENSE_LOCK_MSG,
        }

    def seed_religious_memories_once(self) -> int:
        if self._get_app_meta("religious_seed_done", ""):
            return 0
        try:
            from agent.religious_knowledge import get_religious_seed_entries
        except Exception:
            return 0
        try:
            entries = get_religious_seed_entries() or []
        except Exception:
            return 0
        inserted = 0
        for item in entries:
            if not isinstance(item, dict):
                continue
            txt = str(item.get("content") or item.get("summary") or "").strip()
            if not txt:
                continue
            self.add_memory(
                txt,
                tier="archive",
                category="religion",
                app_context="islam",
                enqueue_sync=False,
            )
            inserted += 1
        if inserted > 0:
            self._set_app_meta("religious_seed_done", str(inserted))
        return inserted

    # ---------------- DB Health, Stats & Safe Backup ----------------
    def get_db_stats(self) -> dict[str, Any]:
        tables = [
            "sessions",
            "messages",
            "memories",
            "tasks",
            "reminders",
            "outputs",
            "routines",
            "activity_logs",
            "workflows",
            "clipboard_history",
            "connected_accounts",
            "execution_reflections",
            "user_preferences",
            "learned_skills",
            "installed_apps",
            "knowledge_entities",
            "knowledge_relations",
            "media_artifacts",
            "self_learning_sessions",
            "self_directives",
            "learned_repos",
            "sync_outbox",
            "license_codes",
            "app_meta",
        ]
        counts: dict[str, int] = {}
        with self._lock:
            for tbl in tables:
                try:
                    counts[tbl] = int(self._conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                except sqlite3.Error:
                    counts[tbl] = 0
            fts_counts: dict[str, int] = {}
            if self._fts5_enabled:
                for ft in ("fts_messages", "fts_memories", "fts_apps", "fts_skills", "fts_knowledge"):
                    try:
                        fts_counts[ft] = int(self._conn.execute(f"SELECT COUNT(*) FROM {ft}").fetchone()[0])
                    except sqlite3.Error:
                        fts_counts[ft] = 0
            jm = str(self._conn.execute("PRAGMA journal_mode;").fetchone()[0])
            sqlite_ver = str(self._conn.execute("SELECT sqlite_version();").fetchone()[0])
            page_size = int(self._conn.execute("PRAGMA page_size;").fetchone()[0])
            page_count = int(self._conn.execute("PRAGMA page_count;").fetchone()[0])
        db_size = self._db_path.stat().st_size if self._db_path.exists() else 0
        wal_path = Path(f"{self._db_path}-wal")
        wal_size = wal_path.stat().st_size if wal_path.exists() else 0
        return {
            "db_path": str(self._db_path),
            "db_size_bytes": db_size,
            "wal_size_bytes": wal_size,
            "journal_mode": jm,
            "sqlite_version": sqlite_ver,
            "fts5_enabled": self._fts5_enabled,
            "page_size": page_size,
            "page_count": page_count,
            "counts": counts,
            "fts_counts": fts_counts,
        }

    def integrity_check(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("PRAGMA integrity_check;").fetchall()
            results = [str(r[0]) for r in rows]
        ok = results == ["ok"]
        return {
            "ok": ok,
            "integrity": results,
            "stats": self.get_db_stats(),
        }

    def backup_db(self, dest_path: Path | str | None = None) -> dict[str, Any]:
        if dest_path is None:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            target = self._db_path.parent / "backups" / f"soony_backup_{stamp}.db"
        else:
            target = Path(dest_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn.commit()
            try:
                self._conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            except sqlite3.Error:
                pass
            dst = sqlite3.connect(str(target))
            try:
                self._conn.backup(dst)
                dst.commit()
            finally:
                dst.close()
        return {
            "ok": target.exists(),
            "path": str(target),
            "size_bytes": target.stat().st_size if target.exists() else 0,
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()
