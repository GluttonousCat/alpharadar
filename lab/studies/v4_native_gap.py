"""Compare a frozen gap-recovery grid on the original V4 portfolio tape."""

import argparse
from pathlib import Path

from core.local_state import read_json
from lab.quant.v4_native_gap import gap_rules, gap_scores
from skills.quant.v4_signal_search import SignalRule
from workflows.quant.features.v4_native_events import SOURCES
from lab.studies.v4_extension_search import SelectorExtension
from lab.studies.v4_native_search import load_native_study
from lab.studies.v4_universe_search import run_search


def gap_extension(folder, clock):
    members = read_json(folder / "manifest.json", strict=True)["members"]

    def prepare(book, destination=None):
        scores, evidence = gap_scores(book, members, clock)
        if destination is not None:
            evidence.to_pickle(destination / "gap_evidence.pkl")
        return scores

    files = (
        *SOURCES,
        "lab/quant/v4_sector_signal.py",
        "lab/quant/v4_native_gap.py",
        "lab/studies/v4_native_search.py",
        "lab/studies/v4_native_gap.py",
    )
    return SelectorExtension("native_gap", [SignalRule(), *gap_rules()], files, prepare)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder.resolve()
    stocks, ctx, provenance = load_native_study(folder)
    print(
        run_search(
            stocks,
            ctx,
            folder / "search",
            provenance,
            extension=gap_extension(folder, ctx.clock),
        )
    )
