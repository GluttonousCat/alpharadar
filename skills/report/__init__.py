__all__ = ["ReportSkill"]


def __getattr__(name):
    if name == "ReportSkill":
        from skills.report.skill import ReportSkill

        return ReportSkill
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
