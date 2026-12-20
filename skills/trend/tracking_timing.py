"""Per-request wall time. Repeated stages (notably exit batches) accumulate."""
from contextvars import ContextVar
from time import perf_counter

_current = ContextVar("tracking_timing", default=None)


def _now():
    try:
        return perf_counter()
    except Exception:
        return None


class TrackingTiming:
    def __init__(self):
        self.started = self.previous = _now()
        self.stage = "dispatch"
        self.as_of = self.cohort = None
        self.counts = dict(snapshots=0, episodes=0, stocks=0, exit_batches=0, rows=0)
        self.elapsed = {}

    @classmethod
    def current(cls):
        return _current.get() or cls()

    def run(self, read, *args, **kwargs):
        """Preserve the reader's call contract and isolate concurrent requests."""
        token = _current.set(self)
        try:
            return read(*args, **kwargs)
        finally:
            _current.reset(token)

    def start(self, stage):
        now = _now()
        if now is not None and self.previous is not None:
            self.elapsed[self.stage] = self.elapsed.get(self.stage, 0) + (now - self.previous) * 1000
        self.previous, self.stage = now, stage

    def finish(self):
        self.start(None)
        if self.previous is not None and self.started is not None:
            self.elapsed["total"] = (self.previous - self.started) * 1000
        return {name: round(ms, 3) for name, ms in self.elapsed.items()}
