"""Agent run records: one row per question, its event log, its span tree and the payloads spans point to."""
from storage.schema.connection import all_present, ddl_cursor

DDL_RUN = """
CREATE TABLE IF NOT EXISTS agent.run (
    run_id            UUID PRIMARY KEY,
    session_id        TEXT,
    caller_scope      TEXT,                        -- 'user-<id>-' for web accounts, NULL for local CLI
    input_text        TEXT NOT NULL,
    status            VARCHAR(16) NOT NULL,        -- running / completed / failed / cancelled / interrupted
    outcome           VARCHAR(24),                 -- answered / round_limit / empty_answer / error / client_closed / server_restart
    path              VARCHAR(16),                 -- fast / overview / subagent / full
    domain            VARCHAR(32),
    escalated         BOOLEAN NOT NULL DEFAULT FALSE,
    final_text        TEXT,
    tools             JSONB,                       -- [{name, args, ok, rows}]: what the answer was built on, for follow-ups
    rounds            INTEGER NOT NULL DEFAULT 0,
    llm_calls         INTEGER NOT NULL DEFAULT 0,
    tool_calls        INTEGER NOT NULL DEFAULT 0,
    tool_failures     INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     BIGINT NOT NULL DEFAULT 0,
    completion_tokens BIGINT NOT NULL DEFAULT 0,
    cached_tokens     BIGINT NOT NULL DEFAULT 0,
    first_delta_ms    INTEGER,
    total_ms          INTEGER,
    versions          JSONB NOT NULL DEFAULT '{}'::jsonb,
    error             TEXT,
    replay_of         UUID,
    eval_batch_id     TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at       TIMESTAMPTZ
);
"""

DDL_RUN_SESSION_INDEX = """
CREATE INDEX IF NOT EXISTS run_session_idx ON agent.run (session_id, created_at);
"""

DDL_RUN_CREATED_INDEX = """
CREATE INDEX IF NOT EXISTS run_created_idx ON agent.run (created_at);
"""

DDL_RUN_EVENT = """
CREATE TABLE IF NOT EXISTS agent.run_event (
    run_id  UUID NOT NULL,
    seq     INTEGER NOT NULL,
    type    VARCHAR(24) NOT NULL,
    data    JSONB NOT NULL,
    ts      TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (run_id, seq)
);
"""

DDL_SPAN = """
CREATE TABLE IF NOT EXISTS agent.span (
    span_id      UUID PRIMARY KEY,
    run_id       UUID NOT NULL,
    parent_id    UUID,
    kind         VARCHAR(16) NOT NULL,             -- run / route / round / llm_call / tool_call / pipeline_step
    name         TEXT NOT NULL,
    round_no     INTEGER,
    status       VARCHAR(8) NOT NULL,              -- ok / error
    started_at   TIMESTAMPTZ NOT NULL,
    ended_at     TIMESTAMPTZ NOT NULL,
    duration_ms  INTEGER NOT NULL,
    attrs        JSONB NOT NULL DEFAULT '{}'::jsonb,
    input_ref    JSONB,                            -- a blob sha, or {"messages": [sha, ...]} for model calls
    output_ref   JSONB
);
"""

DDL_SPAN_RUN_INDEX = """
CREATE INDEX IF NOT EXISTS span_run_idx ON agent.span (run_id, started_at);
"""

DDL_BLOB = """
CREATE TABLE IF NOT EXISTS agent.blob (
    sha256      CHAR(64) PRIMARY KEY,
    content     JSONB NOT NULL,
    bytes         INTEGER NOT NULL,
    last_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now()   -- refreshed on every reuse; retention counts from here
);
"""

DDL_BLOB_SEEN_INDEX = """
CREATE INDEX IF NOT EXISTS blob_seen_idx ON agent.blob (last_seen_at);
"""

DDL_SESSION = """
CREATE TABLE IF NOT EXISTS agent.session (
    session_id    TEXT PRIMARY KEY,
    caller_scope  TEXT,
    stock_slots   JSONB NOT NULL DEFAULT '[]'::jsonb,   -- [[ts_code, name], ...], newest first, at most 3
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

# Columns added after a table first shipped: (table, column, type).
AGENT_COLUMNS = (("run", "tools", "JSONB"),)

AGENT_DDL = (DDL_SESSION, DDL_RUN, DDL_RUN_SESSION_INDEX, DDL_RUN_CREATED_INDEX, DDL_RUN_EVENT,
             DDL_SPAN, DDL_SPAN_RUN_INDEX, DDL_BLOB, DDL_BLOB_SEEN_INDEX)


def ensure_agent_schema() -> None:
    with ddl_cursor() as cur:
        cur.execute("SET lock_timeout='5s'")
        cur.execute("CREATE SCHEMA IF NOT EXISTS agent")
        if not all_present(cur, "agent", AGENT_DDL):
            for statement in AGENT_DDL:
                cur.execute(statement)
        cur.execute("SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema = 'agent'")
        present = set(cur.fetchall())
        for table, column, kind in AGENT_COLUMNS:
            if (table, column) not in present:
                cur.execute(f"ALTER TABLE agent.{table} ADD COLUMN IF NOT EXISTS {column} {kind}")
