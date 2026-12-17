export type SoonyPhase = "standby" | "listening" | "thinking" | "researching" | "speaking" | "reminder";

export type ConnectionState = "connecting" | "connected" | "reconnecting" | "offline";
export type FocusMode = 15 | 25 | 45;

export type SpeedMode = "auto" | "fast" | "balanced" | "deep";
export type ThemeMode =
  | "superdesign-void"
  | "aurora-light"
  | "midnight-dark"
  | "frutiger-aero"
  | "emerald-crystal"
  | "pearl"
  | "grey";

export interface SoonySettings {
  user_name: string;
  city?: string;
  wake_word: string;
  wake_cue_text: string;
  wake_cue_variants?: string[];
  wake_mode: "both" | "voice" | "hotkey";
  wake_sensitivity: number;
  noisy_room_mode: boolean;
  mic_gain: number;
  auto_gain_control?: boolean;
  mic_muted: boolean;
  voice_gender?: "female" | "male";
  voice_style?: "soft-lively" | "enthusiastic" | "calm-soft" | "natural";
  tts_engine?: "auto" | "gemini" | "piper" | "edge";
  gemini_tts_voice?: string;
  piper_voice_id?: string;
  tts_voice: string;
  tts_rate: string;
  tts_pitch: string;
  voice_reply_enabled: boolean;
  continuous_window_sec: number;
  speech_pause_grace_sec: number;
  barge_in_enabled: boolean;
  offline_stt_model?: string;
  avatar_model_url?: string;
  screen_awareness: boolean;
  hover_lookup_enabled?: boolean;
  incognito: boolean;
  proactive_mode: boolean;
  proactive_output_mode?: "toast" | "voice" | "silent";
  proactive_interval_sec: number;
  activity_tracking_enabled?: boolean;
  auto_memory_extraction?: boolean;
  startup_briefing?: boolean;
  persona?: "friendly-egyptian" | "chill-smart" | "excited-inventor" | "lazy-sleepy";
  allow_casual_slang?: boolean;
  outputs_dir?: string;
  allowed_directories?: string[];
  full_pc_control?: boolean;
  agent_confirm_mode?: "ask_important" | "full_with_destructive_confirm" | "full_autonomous";
  gmail_enabled?: boolean;
  gmail_email?: string;
  gmail_app_password?: string;
  gmail_app_password_configured?: boolean;
  gmail_quiet_night?: boolean;
  gaming_mode: boolean;
  auto_detect_gaming?: boolean;
  hud_position?: "top-left" | "top-right";
  hud_opacity?: number;
  show_gaming_timer?: boolean;
  tts_volume?: number;
  lite_mode: boolean;
  dynamic_island: boolean;
  startup_with_windows: boolean;
  auto_launch?: boolean;
  background_mode?: boolean;
  theme: ThemeMode;
  speed_mode: SpeedMode;
  gemini_api_key: string;
  groq_api_key: string;
  openrouter_api_key: string;
  gemini_api_key_configured?: boolean;
  groq_api_key_configured?: boolean;
  openrouter_api_key_configured?: boolean;
  ollama_enabled: boolean;
  ollama_url: string;
  ollama_model: string;
  privacy_blacklist: string[];
  cloud_db_provider?: string;
  cloud_db_url?: string;
  cloud_db_key_configured?: boolean;
  cloud_sync_repo?: string;
  github_token_configured?: boolean;
  github_auto_push?: boolean;
  auto_daily_study_enabled?: boolean;
  daily_study_min_minutes?: number;
  hotkeys: {
    toggle_window?: string;
    wake: string;
    silent_ask: string;
    incognito: string;
    mute_mic: string;
    cancel: string;
    gaming_mode: string;
  };
}

export interface ChatSession {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatAttachment {
  path: string;
  name: string;
  kind: "image" | "video" | "document";
  mime?: string;
  url?: string;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string;
  model_used?: string;
  speed_tier?: string;
  latency_ms?: number;
  has_screen?: boolean;
  attachments?: ChatAttachment[];
  output_files?: string[];
  created_at?: string;
}

export interface SystemHealth {
  phase: SoonyPhase;
  backend_ram_mb: number;
  electron_ram_mb: number;
  total_soony_ram_mb: number;
  ram_budget_mb: number;
  within_budget: boolean;
  backend_cpu_pct: number;
  system_cpu_pct: number;
  system_ram_pct: number;
  disk_free_gb?: number;
  disk_budget_ok?: boolean;
  last_provider: string;
  last_latency_ms: number | null;
  wake_model_ready?: boolean;
  wake_model_downloaded?: boolean;
  custom_wake_ready?: boolean;
  custom_wake_count?: number;
  silero_vad_ready?: boolean;
  whisper_model_ready?: boolean;
  piper_voice_ready?: boolean;
  gemini_voice_pack_ready?: boolean;
  gemini_voice_pack_count?: number;
  tts_engine?: string;
  audio_devices?: {
    input_name: string;
    output_name: string;
  };
}

export interface TtsLipState {
  level: number;
  open: number;
  wide: number;
  round: number;
}

export interface AgentPlanState {
  goal: string;
  understanding: string;
  steps: { step: number; action: string; description: string }[];
}

export interface AgentLastResult {
  ok: boolean;
  state?: string;
  goal?: string;
  message: string;
  output_path?: string;
  steps?: string[];
  finished_at?: number;
}

export interface LogEntry {
  id: number;
  ts: string;
  level: string;
  category: string;
  message: string;
}

export interface SoonyTask {
  id: string;
  title: string;
  priority: "low" | "medium" | "high";
  status: "todo" | "doing" | "done";
  deadline: string;
  subtasks: { title: string; done: boolean }[];
  source: string;
  created_at: string;
}

export interface SoonyReminder {
  id: string;
  title: string;
  due_at: string;
  status: "pending" | "fired" | "done";
  repeat_rule: string;
  created_at: string;
}

export interface SoonyOutput {
  id: string;
  title: string;
  kind: string;
  content: string;
  file_path: string;
  folder_path: string;
  created_at: string;
}

export interface SoonyRoutine {
  id: string;
  name: string;
  icon: string;
  apps: string[];
  urls: string[];
  gaming_mode: boolean;
  theme: string;
  system_hint: string;
  active_count: number;
  last_used_at: string;
}

export interface MemoryNode {
  id: string;
  label: string;
  content: string;
  tier: "root" | "core" | "working" | "episodic" | "archive";
  category: string;
  app_context?: string;
  created_at?: string;
  x: number;
  y: number;
}

export interface MemoryEdge {
  source: string;
  target: string;
  kind: string;
}

export interface ActivitySummary {
  days: number;
  total_minutes: number;
  top_apps: { process_name: string; category: string; minutes: number }[];
  by_category: { category: string; minutes: number }[];
}

export interface SoonySkill {
  id: string;
  family: string;
  title_ar: string;
  description_ar: string;
  examples: string[];
  dangerous: boolean;
  requires_confirm: boolean;
  args_hint: string;
  runs: number;
}

export interface SoonyWorkflow {
  id: string;
  name: string;
  description: string;
  steps: { skill_id: string; args?: Record<string, unknown> }[];
  run_count: number;
  created_at: string;
}

export interface ModeBriefing {
  routine_id: string;
  routine_name: string;
  theme?: string;
  gaming_mode: boolean;
  launched: string[];
  system_hint?: string;
  open_tasks: { id: string; title: string; priority: string }[];
  open_tasks_count: number;
  pending_reminders_count: number;
}

export interface WorkspaceAffordanceState {
  process_name: string;
  title: string;
  is_browser: boolean;
  suggestions: string[];
  incognito?: boolean;
  masked?: boolean;
}

export interface ClipboardEntry {
  id: string;
  content: string;
  preview: string;
  kind: "text" | "url" | "json" | "code" | "email";
  source_app: string;
  pinned: boolean | number;
  created_at: string;
}

export interface AgentClarificationOption {
  id: string;
  label: string;
  resolved_goal: string;
}

export interface AgentClarification {
  id: string;
  original_goal: string;
  kind: string;
  question: string;
  app_key?: string;
  options: AgentClarificationOption[];
  session_id?: string;
}

export interface AccountFieldMeta {
  key: string;
  label: string;
  secret: boolean;
  placeholder: string;
}

export interface ConnectedAccount {
  provider: string;
  display_name: string;
  category: string;
  auth_kind: "api+browser" | "browser" | "api";
  fields: AccountFieldMeta[];
  login_url: string;
  capabilities_ar: string;
  connected: boolean;
  status: string;
  account_label: string;
  masked_fields: Record<string, string>;
  last_checked_at?: string;
}

export interface InstalledAppEntry {
  name: string;
  category?: string;
  app_id?: string;
  exe_path?: string;
  launch_kind?: string;
}

export interface DbStatsSummary {
  ok?: boolean;
  sessions?: number;
  memories?: number;
  tasks?: number;
  outputs?: number;
  installed_apps?: number;
  fts5_enabled?: boolean;
}

export interface LicenseStatus {
  ok?: boolean;
  total_codes?: number;
  standard_codes?: number;
  online_codes?: number;
  activated: boolean;
  activated_code?: string;
  activated_tier?: string;
  admin_active?: boolean;
  admin_remaining_sec?: number;
  admin_idle_timeout_sec?: number;
  admin_expired_reason?: string;
  bound_ip: string;
  current_ip: string;
  needs_activation: boolean;
  app_locked: boolean;
  mismatch_attempts: number;
  version: string;
}

export interface LicenseActivateResult {
  ok: boolean;
  activated: boolean;
  locked?: boolean;
  app_locked?: boolean;
  attempt: number;
  error_code?: string;
  whatsapp?: string;
  code?: string;
  bound_ip?: string;
  admin_active?: boolean;
  admin_idle_timeout_sec?: number;
  tier?: string;
  message: string;
}

export interface AppUpdateInfo {
  current_version: string;
  latest_version: string;
  update_available: boolean;
  release_url: string;
  repo?: string;
  message: string;
}

export interface OutputDocumentEntry {
  name: string;
  stem?: string;
  title?: string;
  path: string;
  ext: string;
  kind?: string;
  size_kb: number;
  estimated_pages: number;
  mtime: number;
  modified_at?: string;
  media_url?: string;
}
