"""Quant research kept apart from production: studies, fixed backtests, research inputs and research-only rules.

Research may import any production layer; no production layer may import lab (checked by
workflows.diagnostics.check_boundaries).
"""
