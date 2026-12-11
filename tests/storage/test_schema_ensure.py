"""Schema is created on the dedicated DDL connection, and only where something is missing."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, Event
from unittest.mock import Mock

import pytest

from storage.schema import aliases, connection, financial, industry, reports, stock, views


class Cursor:
    """Answers the existence probes and records every statement."""

    def __init__(self, present, columns=2, missing=(), empty=False, fact_widths=()):
        self.present, self.columns, self.missing, self.empty = present, columns, set(missing), empty
        self.fact_widths = list(fact_widths)
        self.statements, self.batches, self.sql, self.params = [], [], None, None

    def execute(self, sql, params=None):
        self.sql, self.params = " ".join(sql.split()), params
        self.statements.append(self.sql)

    def executemany(self, sql, seq_of_params):
        self.batches.append((sql, list(seq_of_params)))

    def fetchall(self):
        return self.fact_widths if "report_fact" in self.sql else []     # widths of the fact table's text columns

    def fetchone(self):
        if "information_schema.columns" in self.sql:                 # the stock_basic column probe
            return (self.columns,)
        if "pg_class" in self.sql and self.params:                                    # objects that already exist
            names = self.params[1]
            return (len([n for n in names if self.present and n not in self.missing]),)
        return None if self.empty else (1,)                         # the alias table has rows


@pytest.fixture
def ddl(monkeypatch):
    state = {"cursor": None, "opened": []}

    @contextmanager
    def ddl_cursor():
        state["opened"].append(True)
        yield state["cursor"]

    for module in (stock, financial, reports, views, aliases):
        monkeypatch.setattr(module, "ddl_cursor", ddl_cursor, raising=False)
    monkeypatch.setattr(connection, "ddl_cursor", ddl_cursor)
    monkeypatch.setattr(stock, "_ensured", False)
    monkeypatch.setattr(financial, "_ensured", False)
    monkeypatch.setattr(reports, "_report_schema_ensured", False)
    monkeypatch.setattr(reports, "_report_structure_ensured", False)
    monkeypatch.setattr(views, "_ensured", False)
    monkeypatch.setattr(aliases, "_ensured", False)
    monkeypatch.setattr(industry, "_ensured", set())

    def use(present, columns=2, missing=(), empty=False, fact_widths=()):
        state["cursor"] = Cursor(present, columns, missing, empty, fact_widths)
        return state["cursor"]

    use.opened = state["opened"]
    return use


def normalized(statements):
    return [" ".join(statement.split()) for statement in statements]


def test_presence_covers_every_table_index_and_view_the_ddl_creates():
    statements = [
        "CREATE TABLE IF NOT EXISTS fin.income (id int)",
        "CREATE INDEX IF NOT EXISTS idx_a ON fin.income (id)",
        "CREATE OR REPLACE VIEW fin.v AS SELECT 1",
    ]
    present, missing = Cursor(present=True), Cursor(present=False)
    assert connection.all_present(present, "fin", statements)
    assert present.params == ("fin", ["income", "idx_a", "v"])
    assert not connection.all_present(missing, "fin", statements)


def test_stock_schema_runs_no_ddl_when_everything_is_present(ddl):
    cursor = ddl(present=True)
    stock.ensure_stock_schema()
    stock.ensure_stock_schema()
    assert len(cursor.statements) == 3          # lock timeout and the two probes
    assert cursor.statements[0] == "SET lock_timeout='5s'"
    assert ddl.opened == [True]                 # checked once per process


def test_missing_stock_objects_are_created_on_the_ddl_connection(ddl):
    cursor = ddl(present=False)
    stock.ensure_stock_schema()
    assert cursor.statements[3:] == normalized(stock.ALL_DDL)


def test_a_database_predating_the_industry_columns_gets_only_the_alter(ddl):
    cursor = ddl(present=True, columns=1)
    stock.ensure_stock_schema()
    assert len(cursor.statements) == 4
    assert cursor.statements[-1].startswith(
        "ALTER TABLE stock.stock_basic ADD COLUMN IF NOT EXISTS industry_l1"
    )


def test_financial_schema_runs_no_ddl_when_everything_is_present(ddl):
    cursor = ddl(present=True)
    financial.ensure_fin_schema()
    financial.ensure_fin_schema()
    assert len(cursor.statements) == 2 and ddl.opened == [True]


def test_missing_financial_objects_are_created_on_the_ddl_connection(ddl):
    cursor = ddl(present=False)
    financial.ensure_fin_schema()
    assert cursor.statements[2:] == normalized(financial.FIN_ALL_DDL)


def test_report_schema_runs_no_ddl_when_everything_is_present(ddl):
    cursor = ddl(present=True)
    reports.ensure_report_schema()
    reports.ensure_report_schema()
    assert len(cursor.statements) == 2 and ddl.opened == [True]


def test_missing_report_objects_are_created_on_the_ddl_connection(ddl):
    cursor = ddl(present=False)
    reports.ensure_report_schema()
    assert cursor.statements[2:] == normalized(reports.REPORT_DDL)


def test_report_structure_schema_runs_no_ddl_when_everything_is_present(ddl):
    cursor = ddl(present=True, fact_widths=[("subject", 300), ("period", 300), ("unit", 300), ("value", None)])
    reports.ensure_report_structure_schema()
    reports.ensure_report_structure_schema()
    assert len(cursor.statements) == 2 and ddl.opened == [True]     # object and width probes


def test_a_database_predating_the_wide_fact_columns_gets_only_the_alters(ddl):
    cursor = ddl(present=True, fact_widths=[("subject", 128), ("period", 300), ("unit", 32), ("value", None)])
    reports.ensure_report_structure_schema()
    assert cursor.statements[2:] == [
        "ALTER TABLE fin.report_fact ALTER COLUMN subject TYPE VARCHAR(300)",
        "ALTER TABLE fin.report_fact ALTER COLUMN unit TYPE VARCHAR(300)",
    ]


def test_a_new_database_gets_fact_columns_as_wide_as_the_upgrade_makes_them():
    for column, limit in reports.DDL_REPORT_FACT_UPGRADES:
        assert f"{column} VARCHAR({limit})" in " ".join(reports.DDL_REPORT_FACT.split())


@pytest.mark.parametrize(("ensure", "flag"), [
    (reports.ensure_report_schema, "_report_schema_ensured"),
    (reports.ensure_report_parse_schema, "_report_parse_ensured"),
    (reports.ensure_report_structure_schema, "_report_structure_ensured"),
    (reports.ensure_report_analysis_columns, "_report_analysis_cols_ensured"),
])
def test_report_schema_opens_one_ddl_connection_on_concurrent_first_use(monkeypatch, ensure, flag):
    monkeypatch.setattr(reports, flag, False)
    opened, duplicate = [], Event()
    cursor = Cursor(present=True, fact_widths=[("unit", 32)])
    workers = 6
    ready = Barrier(workers + 1)

    @contextmanager
    def ddl_cursor():
        opened.append(True)
        if len(opened) > 1:
            duplicate.set()
        duplicate.wait(timeout=0.1)
        yield cursor

    def run():
        ready.wait(timeout=5)
        ensure()

    monkeypatch.setattr(reports, "ddl_cursor", ddl_cursor)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = [pool.submit(run) for _ in range(workers)]
        ready.wait(timeout=5)
        for task in tasks:
            task.result(timeout=5)
    assert opened == [True]


def test_failed_report_schema_upgrade_can_retry(monkeypatch):
    monkeypatch.setattr(reports, "_report_parse_ensured", False)
    calls = []
    cursor = Cursor(present=True)

    @contextmanager
    def ddl_cursor():
        calls.append(True)
        yield cursor
        if len(calls) == 1:
            raise RuntimeError("connection close failed")

    monkeypatch.setattr(reports, "ddl_cursor", ddl_cursor)
    with pytest.raises(RuntimeError, match="connection close failed"):
        reports.ensure_report_parse_schema()
    assert not reports._report_parse_ensured
    reports.ensure_report_parse_schema()
    assert reports._report_parse_ensured and calls == [True, True]


def test_industry_tables_are_checked_once_per_process(ddl):
    cursor = ddl(present=True)
    industry.ensure_industry_schema()
    industry.ensure_industry_schema()
    assert len(cursor.statements) == 2 and ddl.opened == [True]


def test_missing_industry_tables_are_created_on_the_ddl_connection(ddl):
    cursor = ddl(present=False)
    industry.ensure_industry_schema()
    assert cursor.statements[2:] == normalized(
        [industry.DDL_INDEX_CLASSIFY, industry.DDL_STOCK_INDUSTRY]
    )


def test_chain_extract_is_checked_once_per_process(ddl):
    cursor = ddl(present=True)
    industry.ensure_chain_extract_schema()
    industry.ensure_chain_extract_schema()
    assert len(cursor.statements) == 2 and ddl.opened == [True]


def test_missing_chain_extract_is_created_on_the_ddl_connection(ddl):
    cursor = ddl(present=False)
    industry.ensure_chain_extract_schema()
    assert cursor.statements[2:] == normalized([industry.DDL_CHAIN_EXTRACT])


def test_only_the_missing_view_is_created(ddl):
    # The industry view is the one a rebuilt database lacks; the two wide views already exist.
    cursor = ddl(present=True, missing={"v_industry_current"})
    views.ensure_views()
    assert ddl.opened == [True]
    assert cursor.statements[-1] == " ".join(views.DDL_VIEW_INDUSTRY_CURRENT.split())
    assert [s for s in cursor.statements if s.startswith("CREATE")] == [cursor.statements[-1]]
    assert len(cursor.statements) == 5              # lock timeout, three probes, one view


def test_views_are_probed_once_per_process(ddl):
    cursor = ddl(present=True)
    views.ensure_views()
    views.ensure_views()
    assert len(cursor.statements) == 4 and ddl.opened == [True]   # lock timeout and three probes


def test_the_industry_view_reads_the_mapping_and_classification_tables():
    view = views.DDL_VIEW_INDUSTRY_CURRENT
    assert "stock.stock_industry m" in view and "stock.index_classify c" in view
    assert "industry_l1" in view and "industry_l2" in view and "m.out_date IS NULL" in view


def test_alias_table_is_neither_created_nor_seeded_when_it_has_rows(ddl):
    cursor = ddl(present=True, empty=False)
    aliases.ensure_stock_alias()
    aliases.ensure_stock_alias()
    assert len(cursor.statements) == 3 and ddl.opened == [True]     # lock timeout, probe, row check
    assert cursor.batches == []


def test_a_missing_alias_table_is_created_and_seeded(ddl):
    cursor = ddl(present=False, empty=True)
    aliases.ensure_stock_alias()
    assert cursor.statements[2] == " ".join(aliases.DDL_STOCK_ALIAS.split())
    seeded = dict(cursor.batches[0][1])
    assert seeded["茅台"] == "600519.SH" and len(seeded) == len(aliases.SEED_ALIASES)


def test_an_empty_alias_table_gets_the_seed_without_being_recreated(ddl):
    cursor = ddl(present=True, empty=True)
    aliases.ensure_stock_alias()
    assert aliases.DDL_STOCK_ALIAS.strip() not in cursor.statements
    assert len(cursor.batches) == 1 and "ON CONFLICT (alias) DO NOTHING" in cursor.batches[0][0]


def test_legacy_initialisers_leave_the_business_connection_alone(ddl):
    ddl(present=True)
    business = Mock()
    stock.init_schema(business)
    financial.init_fin_schema(business)
    reports.init_report_schema(business)
    views.init_views(business)
    assert business.mock_calls == []
