"""Scopes and events for the engine: a small in-process take on the Cordis model DSH runs on.

A scope owns what is registered through it. A listener (on) or an effect (effect) is released
when its scope is disposed, last registered first, so a finished run cannot leave a subscriber
behind. An event reaches the listeners of the emitting scope and then of each ancestor: an
observer installed once on ROOT sees every run, a subscriber on one run's scope sees only that
run, and sibling scopes never see each other.

Dispatch is synchronous and never raises into the emitter: a listener that fails is logged and
the others still run. Listeners run on the emitter's thread, so they must not block. The events
the engine emits, with their payloads, are listed in docs/agents/agent_loop.md (section 1.5).
"""
from __future__ import annotations

import threading
from typing import Any, Callable, Dict, List, Optional

from core.logger import get_logger

logger = get_logger(__name__)

Listener = Callable[..., Any]
Disposer = Callable[[], None]


class Context:
    """A registration scope in a tree; ROOT is the process-wide one."""

    def __init__(self, name: str, parent: Optional["Context"] = None) -> None:
        self.name = name
        self.parent = parent
        self._lock = threading.Lock()
        self._listeners: Dict[str, List[Listener]] = {}   # in registration order
        self._undo: List[Disposer] = []                   # released last registered first
        self._disposed = False

    def child(self, name: str) -> "Context":
        """A scope whose events this one also hears and which does not outlive it."""
        scope = Context(name, self)
        self.effect(lambda: (lambda: scope.dispose()))
        return scope

    def effect(self, register: Callable[[], Disposer]) -> Disposer:
        """Run `register`, which returns how to undo itself; that undo runs when this scope is
        disposed. It is returned too, so the caller may undo earlier."""
        undo = register()
        with self._lock:
            stale = self._disposed
            if not stale:
                self._undo.append(undo)
        if stale:            # disposed while register() ran: nothing may stay registered
            _release(self.name, undo)
        return undo

    def on(self, event: str, listener: Listener) -> Disposer:
        """Listen for `event` raised on this scope or a descendant; returns the unsubscribe."""

        def register() -> Disposer:
            with self._lock:
                self._listeners.setdefault(event, []).append(listener)

            def off() -> None:
                with self._lock:
                    listeners = self._listeners.get(event, [])
                    for i, known in enumerate(listeners):
                        if known is listener:
                            del listeners[i]
                            break
            return off

        return self.effect(register)

    def emit(self, event: str, *args: Any, **payload: Any) -> int:
        """Call every listener of `event`, this scope first and then its ancestors.
        Returns how many ran."""
        ran = 0
        scope: Optional[Context] = self
        while scope is not None:
            with scope._lock:
                listeners = list(scope._listeners.get(event, ()))   # a copy: listeners may (un)subscribe
            for listener in listeners:
                ran += 1
                try:
                    listener(*args, **payload)
                except Exception as error:  # noqa: BLE001 an observer must not cost the run its answer
                    logger.warning("Agent 事件监听器失败 (%s/%s): %s", scope.name, event, error)
            scope = scope.parent
        return ran

    def dispose(self) -> None:
        """Release everything registered here, last registered first. Events raised on this
        scope afterwards reach only its ancestors. Calling it again does nothing."""
        with self._lock:
            undo, self._undo = self._undo, []
            self._listeners.clear()
            self._disposed = True
        for off in reversed(undo):
            _release(self.name, off)


def _release(name: str, undo: Disposer) -> None:
    try:
        undo()
    except Exception as error:  # noqa: BLE001 one stuck undo must not keep the rest registered
        logger.warning("Agent 作用域释放失败 (%s): %s", name, error)


ROOT = Context("root")
NONE = Context("none")   # for a path driven with no run behind it (tests, tools): emits go nowhere
