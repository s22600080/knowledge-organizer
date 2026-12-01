-- Knowledge Organizer 1-A 스키마 (v1.5)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS vaults (
  vault_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  root_path TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('SCANNING','CONNECTED','PATH_NOT_FOUND','ACCESS_DENIED','DISCONNECTED')),
  last_scanned_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS folders (
  folder_id TEXT PRIMARY KEY,
  vault_id TEXT NOT NULL REFERENCES vaults(vault_id),
  parent_id TEXT,
  name TEXT NOT NULL,
  path TEXT NOT NULL,
  path_key TEXT NOT NULL,
  ai_excluded INTEGER NOT NULL DEFAULT 0 CHECK (ai_excluded IN (0,1)),
  doc_count INTEGER NOT NULL DEFAULT 0,
  is_deleted INTEGER NOT NULL DEFAULT 0,
  indexed_at TEXT NOT NULL,
  UNIQUE (vault_id, path_key)
);

CREATE TABLE IF NOT EXISTS documents (
  document_id TEXT PRIMARY KEY,
  vault_id TEXT NOT NULL REFERENCES vaults(vault_id),
  folder_id TEXT,
  ko_id TEXT,                          -- Frontmatter ko_id (중복 허용, id_conflict 로 표시)
  id_conflict INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL,
  path TEXT NOT NULL,
  path_key TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  file_size INTEGER NOT NULL,
  modified_at TEXT NOT NULL,
  indexed_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','MISSING')),
  UNIQUE (vault_id, path_key)
);
CREATE INDEX IF NOT EXISTS idx_documents_ko_id ON documents(vault_id, ko_id);

CREATE TABLE IF NOT EXISTS scan_warnings (
  warning_id TEXT PRIMARY KEY,
  vault_id TEXT NOT NULL,
  code TEXT NOT NULL,          -- ID_CONFLICT | PATH_KEY_COLLISION | READ_ERROR | APP_INSIDE_VAULT
  path TEXT,
  detail TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
  source_id TEXT PRIMARY KEY,
  vault_id TEXT NOT NULL REFERENCES vaults(vault_id),
  input_type TEXT NOT NULL CHECK (input_type IN ('TXT','PASTE')),
  filename TEXT,
  raw_text TEXT NOT NULL,
  normalized_text TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  encoding TEXT NOT NULL DEFAULT 'utf-8',
  status TEXT NOT NULL DEFAULT 'STORED',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sources_hash ON sources(vault_id, content_hash);

CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES sources(source_id),
  vault_id TEXT NOT NULL REFERENCES vaults(vault_id),
  status TEXT NOT NULL CHECK (status IN
    ('UPLOADED','ANALYZING','AWAITING_APPROVAL','ON_HOLD','SAVING','NEEDS_RECOVERY','COMPLETED','REJECTED','FAILED','CANCELLED')),
  current_stage TEXT,
  progress INTEGER NOT NULL DEFAULT 0,
  title_hint TEXT,
  target_folder_id TEXT,
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  error_code TEXT,
  error_message TEXT,
  retry_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  completed_at TEXT
);

CREATE TABLE IF NOT EXISTS analysis_results (
  result_id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES jobs(job_id),
  result_type TEXT NOT NULL DEFAULT 'CREATE' CHECK (result_type = 'CREATE'),
  status TEXT NOT NULL CHECK (status IN
    ('GENERATED','EDITED','REVIEW_REQUIRED','APPROVED','SAVING','SAVED','REJECTED','DEFERRED',
     'CONFLICT','SAVE_FAILED','NEEDS_REANALYSIS','NEEDS_RECOVERY')),
  current_revision_id TEXT,
  target_path TEXT,
  validation_status TEXT,
  validation_errors TEXT NOT NULL DEFAULT '[]',
  validation_warnings TEXT NOT NULL DEFAULT '[]',
  similar_docs TEXT NOT NULL DEFAULT '[]',
  recommended_folder_path TEXT,
  confidence TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS result_revisions (
  revision_id TEXT PRIMARY KEY,
  result_id TEXT NOT NULL REFERENCES analysis_results(result_id),
  revision_no INTEGER NOT NULL,
  parent_revision_id TEXT,
  author_type TEXT NOT NULL CHECK (author_type IN ('AI','USER')),
  proposed_path TEXT NOT NULL,
  markdown_content TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (result_id, revision_no)
);
-- 리비전은 불변
CREATE TRIGGER IF NOT EXISTS trg_revisions_no_update BEFORE UPDATE ON result_revisions
BEGIN SELECT RAISE(ABORT, 'result_revisions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_revisions_no_delete BEFORE DELETE ON result_revisions
BEGIN SELECT RAISE(ABORT, 'result_revisions are immutable'); END;

CREATE TABLE IF NOT EXISTS approval_records (
  approval_id TEXT PRIMARY KEY,
  result_id TEXT NOT NULL REFERENCES analysis_results(result_id),
  revision_id TEXT NOT NULL REFERENCES result_revisions(revision_id),
  action TEXT NOT NULL CHECK (action IN ('APPROVE','REJECT','DEFER')),
  approved_path TEXT,
  approved_content_hash TEXT,
  note TEXT,
  created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_approvals_no_update BEFORE UPDATE ON approval_records
BEGIN SELECT RAISE(ABORT, 'approval_records are immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_approvals_no_delete BEFORE DELETE ON approval_records
BEGIN SELECT RAISE(ABORT, 'approval_records are immutable'); END;

CREATE TABLE IF NOT EXISTS operation_journal (
  operation_id TEXT PRIMARY KEY,
  result_id TEXT NOT NULL REFERENCES analysis_results(result_id),
  approval_id TEXT NOT NULL REFERENCES approval_records(approval_id),
  vault_id TEXT NOT NULL REFERENCES vaults(vault_id),
  operation_type TEXT NOT NULL DEFAULT 'CREATE' CHECK (operation_type = 'CREATE'),
  status TEXT NOT NULL CHECK (status IN
    ('PREPARED','TEMP_WRITTEN','TARGET_VALIDATED','FILE_COMMITTED','DB_COMMITTED','COMPLETED',
     'SAVE_FAILED','NEEDS_RECOVERY','ABORTED')),
  target_path TEXT NOT NULL,
  target_path_key TEXT NOT NULL,
  temp_file_path TEXT,
  expected_new_hash TEXT NOT NULL,
  actual_file_hash TEXT,
  error_code TEXT,
  error_message TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
-- 같은 경로/같은 결과에 활성 저널은 하나만 (P1A-15)
CREATE UNIQUE INDEX IF NOT EXISTS uq_journal_active_path ON operation_journal(vault_id, target_path_key)
  WHERE status IN ('PREPARED','TEMP_WRITTEN','TARGET_VALIDATED','FILE_COMMITTED','DB_COMMITTED','NEEDS_RECOVERY');
CREATE UNIQUE INDEX IF NOT EXISTS uq_journal_active_result ON operation_journal(result_id)
  WHERE status IN ('PREPARED','TEMP_WRITTEN','TARGET_VALIDATED','FILE_COMMITTED','DB_COMMITTED','NEEDS_RECOVERY');

CREATE TABLE IF NOT EXISTS idempotency_keys (
  key TEXT PRIMARY KEY,
  scope TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  response_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS operation_logs (
  log_id TEXT PRIMARY KEY,
  operation_id TEXT NOT NULL,
  stage TEXT NOT NULL,
  level TEXT NOT NULL DEFAULT 'INFO',
  message TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS state_transitions (
  transition_id TEXT PRIMARY KEY,
  result_id TEXT NOT NULL,
  from_status TEXT NOT NULL,
  to_status TEXT NOT NULL,
  transition_code TEXT NOT NULL,
  reason TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_usage (
  usage_id TEXT PRIMARY KEY,
  job_id TEXT,
  stage TEXT NOT NULL,
  model TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'sync',
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
