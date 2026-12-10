"""PostgreSQL schema for periodic-report announcements and parse snapshots."""

from threading import Lock

from storage.schema.connection import all_present, ddl_cursor

DDL_ANNUAL = (
    """
    CREATE SCHEMA IF NOT EXISTS fin;

    CREATE TABLE IF NOT EXISTS fin.annual_doc (
        doc_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        ts_code VARCHAR(16) NOT NULL,
        report_year SMALLINT NOT NULL,
        category VARCHAR(8) NOT NULL CHECK (category IN ('ndbg', 'bndbg')),
        source_key TEXT NOT NULL,
        announcement_id TEXT,
        title TEXT,
        announce_date DATE,
        edition VARCHAR(8) NOT NULL DEFAULT 'unknown'
            CHECK (edition IN ('original', 'revised', 'unknown')),
        is_latest BOOLEAN NOT NULL DEFAULT false,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (ts_code, report_year, category, source_key),
        CHECK (source_key <> 'legacy' OR announcement_id IS NULL),
        CHECK (source_key = 'legacy' OR (
            announcement_id IS NOT NULL AND announcement_id <> ''
            AND source_key = 'aid:' || announcement_id
        ))
    );
    CREATE UNIQUE INDEX IF NOT EXISTS uq_annual_doc_latest
        ON fin.annual_doc (ts_code, report_year, category) WHERE is_latest;

    COMMENT ON TABLE fin.annual_doc IS '年报或半年报公告及来源待核的旧文件';
    COMMENT ON COLUMN fin.annual_doc.source_key IS '同一报告期内的公告来源键';
    COMMENT ON COLUMN fin.annual_doc.report_year IS '报告所属年度';
    COMMENT ON COLUMN fin.annual_doc.announce_date IS '公告披露日';
    COMMENT ON COLUMN fin.annual_doc.edition IS '公告版本类型';
    COMMENT ON COLUMN fin.annual_doc.is_latest IS '同一报告期的最新公告标记';
    """,
    """
    CREATE TABLE IF NOT EXISTS fin.annual_parse (
        parse_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        doc_id BIGINT NOT NULL REFERENCES fin.annual_doc (doc_id) ON DELETE CASCADE,
        is_current BOOLEAN NOT NULL DEFAULT false,
        parser_version TEXT,
        items_path TEXT NOT NULL,
        items_sha256 CHAR(64) NOT NULL,
        check_status VARCHAR(8) NOT NULL CHECK (check_status IN ('pass', 'partial', 'empty')),
        check_fails JSONB NOT NULL DEFAULT '{}',
        repairs JSONB NOT NULL DEFAULT '{}',
        section_titles JSONB NOT NULL DEFAULT '{}',
        section_count INTEGER NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (doc_id, items_sha256)
    );
    CREATE UNIQUE INDEX IF NOT EXISTS uq_annual_parse_current
        ON fin.annual_parse (doc_id) WHERE is_current;

    COMMENT ON TABLE fin.annual_parse IS '公告的一次解析快照';
    COMMENT ON COLUMN fin.annual_parse.is_current IS '当前发布的快照标记';
    COMMENT ON COLUMN fin.annual_parse.parser_version IS '源产物提供的解析器版本';
    COMMENT ON COLUMN fin.annual_parse.items_path IS '解析产物相对项目根目录的路径';
    COMMENT ON COLUMN fin.annual_parse.items_sha256 IS '解析产物原始字节指纹';
    COMMENT ON COLUMN fin.annual_parse.check_fails IS '机检未通过的契约键与原因';
    COMMENT ON COLUMN fin.annual_parse.repairs IS '源产物记录的修复轨迹';
    COMMENT ON COLUMN fin.annual_parse.section_titles IS '章键到章标题的映射';
    COMMENT ON COLUMN fin.annual_parse.section_count IS '快照中的披露项及小节总数';
    """,
    """
    CREATE TABLE IF NOT EXISTS fin.annual_section (
        parse_id BIGINT NOT NULL REFERENCES fin.annual_parse (parse_id) ON DELETE CASCADE,
        section_id CHAR(16),
        section_key VARCHAR(32) NOT NULL,
        sub_idx INTEGER NOT NULL,
        title TEXT NOT NULL,
        body_text TEXT NOT NULL,
        tables JSONB NOT NULL DEFAULT '[]',
        content_sha256 CHAR(64) NOT NULL,
        text_chars INTEGER NOT NULL,
        PRIMARY KEY (parse_id, section_id),
        UNIQUE (parse_id, section_key, sub_idx)
    );
    CREATE INDEX IF NOT EXISTS idx_annual_section_id ON fin.annual_section (section_id);

    COMMENT ON TABLE fin.annual_section IS '解析快照内的披露项或一级小节';
    COMMENT ON COLUMN fin.annual_section.section_id IS '由来源和内容确定的小节锚点';
    COMMENT ON COLUMN fin.annual_section.sub_idx IS '披露项为零，章内小节从一开始';
    COMMENT ON COLUMN fin.annual_section.tables IS '保留表头和单元格顺序的原始表数组';
    COMMENT ON COLUMN fin.annual_section.content_sha256 IS '标题、正文和表格的内容指纹';
    COMMENT ON COLUMN fin.annual_section.text_chars IS '正文字符数';
    """,
)

_ensure_lock = Lock()
_ensured = False


def ensure_annual_schema() -> None:
    """Check and deploy the annual-report schema once per process."""
    global _ensured
    with _ensure_lock:
        if _ensured:
            return
        with ddl_cursor() as cur:
            cur.execute("SET lock_timeout='5s'")
            if not all_present(cur, "fin", DDL_ANNUAL):
                for ddl in DDL_ANNUAL:
                    cur.execute(ddl)
        _ensured = True
