-- Proposed additive schema, contract 0.2.0-rc1. Not a production migration.
-- Existing sessions, commands and events tables must already exist.
PRAGMA foreign_keys = ON;

-- Creation retries cannot use commands, which already requires a session ID.
CREATE TABLE IF NOT EXISTS pilot_starts (
    request_id TEXT PRIMARY KEY NOT NULL,
    fingerprint TEXT NOT NULL,
    session_id TEXT NOT NULL UNIQUE REFERENCES sessions(id),
    result TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS item_revisions (
    revision_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    revision_no INTEGER NOT NULL CHECK (revision_no >= 1),
    family_id TEXT NOT NULL,
    novelty_group_id TEXT NOT NULL,
    intended_use TEXT NOT NULL CHECK (intended_use IN
        ('practice', 'reserved_immediate', 'reserved_delayed', 'legacy_reserved_unassigned')),
    reserved_lineage INTEGER NOT NULL CHECK (reserved_lineage IN (0,1)),
    origin_json TEXT NOT NULL,
    public_json TEXT NOT NULL,
    private_json TEXT NOT NULL,
    content_hash TEXT NOT NULL CHECK (length(content_hash)=64),
    approval_state TEXT NOT NULL CHECK (approval_state IN
        ('draft','in_review','approved','rejected','withdrawn')),
    approval_version INTEGER NOT NULL DEFAULT 0 CHECK (approval_version >= 0),
    created_at TEXT NOT NULL,
    UNIQUE(item_id, revision_no),
    CHECK (intended_use='practice' OR reserved_lineage=1),
    CHECK (intended_use<>'practice' OR reserved_lineage=0),
    CHECK (intended_use<>'legacy_reserved_unassigned' OR approval_state<>'approved')
);

CREATE TRIGGER IF NOT EXISTS item_revision_immutable
BEFORE UPDATE OF revision_id,item_id,revision_no,family_id,novelty_group_id,
    intended_use,reserved_lineage,origin_json,public_json,private_json,
    content_hash,created_at ON item_revisions
BEGIN SELECT RAISE(ABORT, 'immutable_revision'); END;

CREATE TRIGGER IF NOT EXISTS item_revision_no_delete
BEFORE DELETE ON item_revisions
BEGIN SELECT RAISE(ABORT, 'retain_revision_history'); END;

CREATE TABLE IF NOT EXISTS content_events (
    event_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    fingerprint TEXT NOT NULL,
    revision_id TEXT NOT NULL REFERENCES item_revisions(revision_id),
    approval_version INTEGER NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    UNIQUE(revision_id, approval_version)
);
CREATE TRIGGER IF NOT EXISTS content_events_no_update
BEFORE UPDATE ON content_events
BEGIN SELECT RAISE(ABORT, 'append_only_content_event'); END;
CREATE TRIGGER IF NOT EXISTS content_events_no_delete
BEFORE DELETE ON content_events
BEGIN SELECT RAISE(ABORT, 'append_only_content_event'); END;

CREATE TABLE IF NOT EXISTS sequence_revisions (
    sequence_revision_id TEXT PRIMARY KEY,
    sequence_id TEXT NOT NULL,
    revision_no INTEGER NOT NULL CHECK (revision_no >= 1),
    manifest_json TEXT NOT NULL,
    content_hash TEXT NOT NULL CHECK (length(content_hash)=64),
    state TEXT NOT NULL CHECK (state IN ('draft','released','withdrawn')),
    state_version INTEGER NOT NULL DEFAULT 0,
    UNIQUE(sequence_id, revision_no)
);
CREATE TRIGGER IF NOT EXISTS sequence_content_immutable
BEFORE UPDATE OF sequence_revision_id,sequence_id,revision_no,manifest_json,content_hash
ON sequence_revisions
BEGIN SELECT RAISE(ABORT, 'immutable_sequence'); END;
CREATE TRIGGER IF NOT EXISTS sequence_no_delete
BEFORE DELETE ON sequence_revisions
BEGIN SELECT RAISE(ABORT, 'retain_sequence_history'); END;

CREATE TABLE IF NOT EXISTS review_jobs (
    job_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    task_id TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK (generation >= 1),
    request_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN
        ('queued','running','completed','needs_retry','blocked_content')),
    job_version INTEGER NOT NULL DEFAULT 0 CHECK (job_version >= 0),
    claim_token TEXT,
    lease_until TEXT,
    input_snapshot_json TEXT NOT NULL,
    input_hash TEXT NOT NULL CHECK (length(input_hash)=64),
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    safe_error_code TEXT,
    result_ref TEXT,
    UNIQUE(session_id,attempt_id,generation),
    UNIQUE(session_id,request_id),
    FOREIGN KEY(session_id,request_id) REFERENCES commands(session_id,request_id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_grade_per_record
ON review_jobs(session_id) WHERE status IN ('queued','running');
CREATE TRIGGER IF NOT EXISTS job_input_immutable
BEFORE UPDATE OF job_id,session_id,task_id,attempt_id,generation,request_id,
    input_snapshot_json,input_hash,created_at ON review_jobs
BEGIN SELECT RAISE(ABORT, 'immutable_review_input'); END;
CREATE TRIGGER IF NOT EXISTS job_no_delete
BEFORE DELETE ON review_jobs
BEGIN SELECT RAISE(ABORT, 'retain_review_history'); END;

-- Application transactions MUST additionally enforce:
-- approval lifecycle, actors, hashes, decision events and CAS together;
-- transitive reserved-source taint and reviewed novelty classifications;
-- complete/approved sequence slots before release;
-- attempt IDs exist in session JSON and original/help snapshots are immutable;
-- terminal outcome + one appended review/event + session update atomically;
-- fencing token/generation on completion and no old-writer access after upgrade.
-- SQL constraints alone do not provide these product guarantees.
