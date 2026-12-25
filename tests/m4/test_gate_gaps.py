"""Gaps found by Claude's M4 deliberate breaks (25 Dec): each test fails when its protection is removed."""
import pytest
from opdesk import context
from m4.test_context import TEAM, seed, pack
from m4.test_forget import erase


def test_forgotten_prospect_context_is_refused_at_assembly(env):
    """Defence in depth: even if an upstream gate missed it, context for a forgotten prospect is never built."""
    seed(env)
    pack(env)                                         # builds before the forget
    erase(env, "prospect", TEAM)
    with pytest.raises(context.ContextOverBudget, match="suppressed context"):
        pack(env)


def test_later_tick_same_virtual_day_does_not_start_a_second_heartbeat(env):
    """M4-10 exactly once: test_10 only replays the same or an earlier tick; a LATER tick before the due time must not
    start another daily heartbeat (break: goal tick runs on every tick)."""
    from datetime import timedelta
    from opdesk import policy
    from m3.test_m3_08_event_loop import Loop, T2
    loop = Loop(env)
    loop.deliver("g1", "tick", {}, T2)
    loop.drain()
    due = env.c.execute("SELECT due_v FROM goals").fetchone()[0]
    later = (policy.vtime(T2) + timedelta(hours=1)).isoformat()
    assert policy.vtime(later) < policy.vtime(due)          # still the same goal period
    loop.deliver("g2", "tick", {}, later)
    loop.drain()
    assert env.c.execute("SELECT count(*) FROM jobs WHERE ref LIKE 'goal:%'").fetchone()[0] == 1
    assert env.c.execute("SELECT count(*) FROM workflows WHERE workflow_id LIKE 'goal:%'").fetchone()[0] == 1
