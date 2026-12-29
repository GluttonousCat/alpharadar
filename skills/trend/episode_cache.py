"""Process-local, bounded storage for completed episode calculations."""
from collections import OrderedDict
from threading import Lock
from time import monotonic


def history_key(end, runs):
    return end, tuple((r["run_id"], r["created_at"]) for r in runs)


class EpisodeCache:
    def __init__(self, ttl=300, max_reports=6):
        self.ttl = ttl
        self.max_reports = max_reports
        self._lock = Lock()
        self._history = {}
        self._reports = OrderedDict()

    def _expire(self, now):
        for entries in (self._history, self._reports):
            for key in list(entries):
                if now >= entries[key][0]:
                    del entries[key]

    def lookup(self, key, variant):
        with self._lock:
            self._expire(monotonic())
            report_key = key, variant
            if report_key in self._reports:
                self._reports.move_to_end(report_key)
                return self._reports[report_key][1], None
            return None, self._history.get(key, (None, None))[1]

    def publish(self, key, variant, history, report):
        # Publish both levels only after all calculations and projection succeed.
        with self._lock:
            now = monotonic()
            self._expire(now)
            if history is not None:
                # One full rolling window is enough for all views and cohorts.
                self._history = {key: (now + self.ttl, history)}
            report_key = key, variant
            self._reports[report_key] = now + self.ttl, report
            self._reports.move_to_end(report_key)
            while len(self._reports) > self.max_reports:
                self._reports.popitem(last=False)
