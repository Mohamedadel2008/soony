-- Unified Central Online PostgreSQL / Supabase Schema for All Soony AI Instances
-- Run once in Supabase SQL Editor, Neon, or PostgreSQL 15+ to unify chats, user profiles,
-- PC activity, skills, self-directives, learned GitHub repos, and autonomous daily study logs.

CREATE TABLE IF NOT EXISTS soony_instances (
    device_id TEXT PRIMARY KEY,
    user_name TEXT DEFAULT '',
    os_info TEXT DEFAULT 'Windows',
    app_version TEXT DEFAULT '1.4.0',
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS soony_sync_events (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    operation TEXT NOT NULL DEFAULT 'upsert',
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_soony_sync_events_device_time
    ON soony_sync_events (device_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_soony_sync_events_entity
    ON soony_sync_events (entity_type, entity_id);

CREATE TABLE IF NOT EXISTS soony_messages (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    provider TEXT DEFAULT '',
    model_used TEXT DEFAULT '',
    speed_tier TEXT DEFAULT '',
    latency_ms DOUBLE PRECISION DEFAULT 0,
    has_screen BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_soony_messages_session ON soony_messages (device_id, session_id, created_at);

CREATE TABLE IF NOT EXISTS soony_memories (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    content TEXT NOT NULL,
    tier TEXT DEFAULT 'core',
    category TEXT DEFAULT 'general',
    app_context TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS soony_user_profiles (
    pref_key TEXT NOT NULL,
    device_id TEXT NOT NULL,
    pref_value TEXT NOT NULL,
    category TEXT DEFAULT 'general',
    source TEXT DEFAULT 'observed',
    confidence DOUBLE PRECISION DEFAULT 0.85,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (device_id, pref_key)
);

CREATE TABLE IF NOT EXISTS soony_activity_logs (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    process_name TEXT NOT NULL,
    window_title TEXT DEFAULT '',
    category TEXT DEFAULT 'other',
    duration_sec INTEGER DEFAULT 30,
    recorded_date TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_soony_activity_date ON soony_activity_logs (device_id, recorded_date);

CREATE TABLE IF NOT EXISTS soony_execution_reflections (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    goal TEXT NOT NULL,
    app_context TEXT DEFAULT '',
    action_kind TEXT DEFAULT '',
    succeeded BOOLEAN DEFAULT TRUE,
    outcome_summary TEXT DEFAULT '',
    lesson TEXT DEFAULT '',
    confidence DOUBLE PRECISION DEFAULT 1.0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS soony_learned_skills (
    skill_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    kind TEXT DEFAULT 'workflow',
    trigger_patterns JSONB DEFAULT '[]'::jsonb,
    definition JSONB DEFAULT '{}'::jsonb,
    safety_level TEXT DEFAULT 'confirm',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS soony_self_directives (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    title TEXT DEFAULT '',
    directive TEXT NOT NULL,
    category TEXT DEFAULT 'general',
    source_repo TEXT DEFAULT '',
    priority DOUBLE PRECISION DEFAULT 1.0,
    enabled BOOLEAN DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_soony_directives_priority ON soony_self_directives (enabled, priority DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS soony_learned_repos (
    repo_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    full_name TEXT NOT NULL,
    url TEXT DEFAULT '',
    description TEXT DEFAULT '',
    stars INTEGER DEFAULT 0,
    language TEXT DEFAULT '',
    topics JSONB DEFAULT '[]'::jsonb,
    summary TEXT DEFAULT '',
    extracted_skills JSONB DEFAULT '[]'::jsonb,
    last_studied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS soony_learning_sessions (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    study_date TEXT NOT NULL,
    status TEXT DEFAULT 'idle',
    topic TEXT DEFAULT '',
    active_seconds DOUBLE PRECISION DEFAULT 0,
    target_seconds DOUBLE PRECISION DEFAULT 3600,
    cycles_count INTEGER DEFAULT 0,
    repos_learned INTEGER DEFAULT 0,
    skills_added INTEGER DEFAULT 0,
    directives_added INTEGER DEFAULT 0,
    last_summary TEXT DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS soony_media_artifacts (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT DEFAULT '',
    path TEXT NOT NULL,
    prompt TEXT DEFAULT '',
    metadata JSONB DEFAULT '{}'::jsonb,
    session_id TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS soony_schema_meta (
    meta_key TEXT PRIMARY KEY,
    meta_value TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS soony_license_codes (
    code TEXT PRIMARY KEY,
    batch_index INTEGER DEFAULT 0,
    tier TEXT DEFAULT 'standard',
    code_hash TEXT DEFAULT '',
    cohort_version TEXT DEFAULT 'v2-1.4.18',
    status TEXT NOT NULL DEFAULT 'unused',
    bound_ip TEXT DEFAULT '',
    bound_device_id TEXT DEFAULT '',
    failed_attempts INTEGER DEFAULT 0,
    last_failed_ip TEXT DEFAULT '',
    activated_at TEXT DEFAULT '',
    locked_at TEXT DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE soony_license_codes ADD COLUMN IF NOT EXISTS tier TEXT DEFAULT 'standard';
ALTER TABLE soony_license_codes ADD COLUMN IF NOT EXISTS code_hash TEXT DEFAULT '';
ALTER TABLE soony_license_codes ADD COLUMN IF NOT EXISTS cohort_version TEXT DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_soony_license_status_ip ON soony_license_codes (status, bound_ip);

-- v1.4.18 cohort migration: purge legacy pre-v2 license codes once while preserving v2 100-code bindings (50 standard + 50 cloud_online).
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM soony_schema_meta
        WHERE meta_key = 'license_cohort_version' AND meta_value = 'v2-1.4.18'
    ) THEN
        DELETE FROM soony_license_codes WHERE COALESCE(cohort_version, '') <> 'v2-1.4.18';
        INSERT INTO soony_schema_meta (meta_key, meta_value, updated_at)
        VALUES ('license_cohort_version', 'v2-1.4.18', NOW())
        ON CONFLICT (meta_key) DO UPDATE SET meta_value = EXCLUDED.meta_value, updated_at = NOW();
    END IF;
END $$;
ALTER TABLE soony_license_codes ALTER COLUMN cohort_version SET DEFAULT 'v2-1.4.18';

CREATE TABLE IF NOT EXISTS soony_license_violations (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    expected_ip TEXT DEFAULT '',
    attempted_ip TEXT NOT NULL,
    device_id TEXT DEFAULT '',
    attempt_number INTEGER DEFAULT 1,
    status TEXT DEFAULT 'warning',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_soony_license_viol_code ON soony_license_violations (code, created_at DESC);
