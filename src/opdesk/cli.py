"""Owner command line (local, authenticated with the owner key; agents never run it).

  python -m opdesk.cli forget RUN entry|prospect ID
  python -m opdesk.cli alerts
  python -m opdesk.cli init-owner
  python -m opdesk.cli decide <approval_id> approved|refused
  python -m opdesk.cli close-session <run_id> "<reason>"
  python -m opdesk.cli correct RUN ACTION_ID edit template:<playbook>:<key> "<lesson>"   (new wording on stdin)
  python -m opdesk.cli correct RUN ACTION_ID reject action "<lesson>"
  python -m opdesk.cli corrections RUN
"""
import sys

from . import owner
from .service import Operator


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a:
        print(__doc__)
        return 2
    if a[0] == "forget":
        from . import paths
        lock = paths.lock_data_dir()
    op = Operator()
    if a[0] == "forget" and len(a) == 4:
        from .forget import forget
        forget(op, *a[1:], owner.sign(op.dir, tuple(a)))
        return 0
    if a == ["alerts"]:
        for row in op.conn.execute("SELECT * FROM owner_alerts ORDER BY rowid"):
            print(dict(row))
        return 0
    if a[0] == "init-owner":
        owner.init_key(op.dir)
        print("owner key ready (mode 600) in", op.dir / "owner")
        return 0
    if a[0] == "close-session" and len(a) == 3:
        ok = op.close_session(a[1], owner.sign(op.dir, ("close_session", a[1], a[2])), a[2])
        print("closed" if ok else "no open session with that run_id")
        return 0 if ok else 1
    if a[0] == "decide" and len(a) == 3:
        from .workflow import WorkflowRunner
        r = WorkflowRunner(op)
        row = op.conn.execute("SELECT action_hash FROM approvals WHERE approval_id=?", (a[1],)).fetchone()
        if row is None:
            print("no such approval")
            return 1
        ok = r.decide(a[1], a[2], owner.sign(op.dir, ("approval", a[1], a[2], row["action_hash"])))
        print("recorded" if ok else "not pending (already decided, expired or cancelled)")
        return 0 if ok else 1
    if a[0] == "correct" and len(a) == 6:
        from . import feedback, registry
        from .db import tx
        _, run, target, verdict, scope, lesson = a
        # the new wording comes from the owner's terminal (stdin): the runtime package opens files only through
        # paths.runtime_open (sandbox rule, tests/m0/test_m0_08)
        text = sys.stdin.read() if verdict == "edit" else None
        who = next(x["who"] for x in registry.load().owner["authority"] if "rule_change" in x["may_approve"])
        proof = owner.sign(op.dir, feedback.signed(run, target, verdict, scope, text, lesson))
        with tx(op.conn):
            cid = feedback.record(op.conn, op.dir, registry.current(op.conn, run, registry.load()), run, target=target,
                                  verdict=verdict, scope=scope, text=text, lesson=lesson, who=who,
                                  at_v=op.conn.execute("SELECT virtual_now FROM sessions WHERE run_id=?",
                                                       (run,)).fetchone()[0], proof=proof)
        print("recorded", cid)
        return 0
    if a[0] == "corrections" and len(a) == 2:
        for row in op.conn.execute("SELECT correction_id, target, verdict, scope, lesson, who, at_v FROM "
                                   "owner_corrections WHERE run_id=? ORDER BY rowid", (a[1],)):
            print(dict(row))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
