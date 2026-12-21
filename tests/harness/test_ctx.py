"""Scopes and events of the engine (harness/ctx.py), and the scope a run gives its subscribers."""
from harness import ctx, run_trace


def test_a_scope_hears_itself_and_its_descendants_but_never_a_sibling():
    root, seen = ctx.Context("root"), {"root": [], "left": [], "right": []}
    root.on("frame", lambda *args: seen["root"].append(args))
    left, right = root.child("left"), root.child("right")
    left.on("frame", lambda *args: seen["left"].append(args))
    right.on("frame", lambda *args: seen["right"].append(args))

    left.child("grandchild").emit("frame", 1, "delta", {"text": "hi"})
    assert seen["root"] == [(1, "delta", {"text": "hi"})]
    assert len(seen["left"]) == 1 and seen["right"] == []      # another run's scope stays invisible


def test_an_event_raised_on_an_ancestor_is_not_heard_below():
    root, below = ctx.Context("root"), []
    root.child("run").on("frame", lambda *args: below.append(args))
    root.emit("frame", 2, "done", {})
    assert below == []


def test_listeners_run_nearest_scope_first_and_in_registration_order():
    root, order = ctx.Context("root"), []
    run = root.child("run")
    root.on("frame", lambda *args: order.append("root a"))
    root.on("frame", lambda *args: order.append("root b"))
    run.on("frame", lambda *args: order.append("run a"))
    run.on("frame", lambda *args: order.append("run b"))
    assert run.emit("frame", 3, "delta", {}) == 4
    assert order == ["run a", "run b", "root a", "root b"]


def test_payload_keywords_reach_every_listener():
    root, seen = ctx.Context("root"), []
    root.on("round", lambda **data: seen.append(data))
    root.emit("round", session_id="s1", round_no=2)
    assert seen == [{"session_id": "s1", "round_no": 2}]


def test_dispose_releases_listeners_and_effects_last_registered_first():
    run, order = ctx.Context("run"), []
    run.effect(lambda: (lambda: order.append("effect 1")))
    run.on("frame", lambda *args: order.append("listener"))
    run.effect(lambda: (lambda: order.append("effect 2")))
    run.emit("frame", 1, "delta", {})
    run.dispose()
    run.dispose()                                  # calling it again does nothing
    run.emit("frame", 2, "delta", {})              # nothing registered here is left
    assert order == ["listener", "effect 2", "effect 1"]


def test_unsubscribing_removes_that_listener_and_leaves_the_rest():
    root, seen = ctx.Context("root"), []
    off = root.on("frame", lambda *args: seen.append("first"))
    root.on("frame", lambda *args: seen.append("second"))
    off()
    off()                                          # twice is harmless
    root.emit("frame", 1, "delta", {})
    assert seen == ["second"]


def test_a_failing_listener_is_skipped_and_the_others_still_run():
    root, seen = ctx.Context("root"), []

    def broken(*args):
        raise RuntimeError("subscriber down")

    root.on("frame", broken)
    root.on("frame", lambda *args: seen.append(args))
    assert root.emit("frame", 7, "delta", {"text": "x"}) == 2
    assert seen == [(7, "delta", {"text": "x"})]


def test_a_listener_added_during_a_dispatch_waits_for_the_next_event():
    root, seen = ctx.Context("root"), []
    root.on("frame", lambda *args: root.on("frame", lambda *later: seen.append("late")))
    root.emit("frame", 1, "delta", {})
    assert seen == []
    root.emit("frame", 2, "delta", {})
    assert seen == ["late"]


def test_a_scope_does_not_outlive_its_parent():
    root, seen = ctx.Context("root"), []
    run = root.child("run")
    run.on("frame", lambda *args: seen.append(args))
    root.dispose()
    run.emit("frame", 1, "delta", {})
    assert seen == []


def test_one_stuck_undo_does_not_keep_the_rest_registered():
    run, order = ctx.Context("run"), []

    def stuck():
        raise RuntimeError("undo failed")

    run.effect(lambda: (lambda: order.append("first")))
    run.effect(lambda: stuck)
    run.dispose()
    assert order == ["first"]


def test_registering_on_a_disposed_scope_is_undone_at_once():
    root, order = ctx.Context("root"), []
    root.dispose()
    root.effect(lambda: (lambda: order.append("undone")))
    root.emit("frame", 1, "delta", {})
    assert order == ["undone"]


def test_none_carries_no_listeners():
    assert ctx.NONE.emit("frame", 1, "delta", {}) == 0 and ctx.NONE.parent is None


# ---------- the scope of one run ----------


def test_a_run_raises_its_frames_in_seq_order_on_its_scope():
    trace = run_trace.RunTrace(None, "你好", session_id="s1")
    seen = []
    trace.ctx.on("frame", lambda *args: seen.append(args))
    trace.event("delta", {"text": "你好"})
    trace.event("delta", {"text": "呀"})
    assert seen == [(1, "delta", {"text": "你好"}), (2, "delta", {"text": "呀"})]
    assert trace.ctx.parent is ctx.ROOT            # the root's observers hear this run too


def test_several_subscribers_may_follow_one_run():
    trace = run_trace.RunTrace(None, "你好")
    first, second = [], []
    trace.ctx.on("frame", lambda *args: first.append(args))
    trace.ctx.on("frame", lambda *args: second.append(args))
    trace.event("delta", {"text": "你好"})
    assert first == second == [(1, "delta", {"text": "你好"})]


def test_a_finished_run_raises_run_finish_and_releases_its_subscribers():
    trace = run_trace.RunTrace(None, "你好", session_id="s1")
    seen, finished = [], []
    trace.ctx.on("frame", lambda *args: seen.append(args))
    off = ctx.ROOT.on("run/finish", lambda **data: finished.append(data))
    try:
        trace.finish("cancelled", "user_cancelled")
        assert finished == [{"session_id": "s1", "status": "cancelled",
                             "outcome": "user_cancelled", "error": None}]
        assert [kind for _, kind, _ in seen] == ["run_finished", "done"]
        trace.event("delta", {})                             # a finished run emits nothing more
        assert trace.ctx.emit("frame", 4, "delta", {}) == 0  # its own listeners are gone
    finally:
        off()                                                # the root scope is shared by every test
