import subprocess
import sys

import pytest


@pytest.mark.parametrize(("module", "options"), [
    ("workflows.market.refresh", [b"--skip-quotes", b"--end"]),
    ("workflows.quant.backtests.reversal_exits", [b"--publish-only", b"--offline"]),
    ("workflows.quant.inputs.cache_mainboard_minutes", [b"--workers"]),
    ("workflows.diagnostics.smoke_mcp_stdio", [b"--args-json"]),
    ("workflows.diagnostics.smoke_mcp_tools", [b"--heavy"]),
    ("workflows.diagnostics.agent_trace", [b"question"]),
    ("workflows.reports.fetch", [b"--max-fetch"]),
    ("workflows.reports.sync", [b"--limit"]),
])
def test_command_help_preserves_options(module, options, pytestconfig):
    result = subprocess.run(
        [sys.executable, "-m", module, "--help"],
        cwd=pytestconfig.rootpath,
        capture_output=True,
        timeout=30,
        check=True,
    )
    for option in options:
        assert option in result.stdout
