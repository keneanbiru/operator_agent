"""Owner command line (local, authenticated with the owner key; agents never run it).

  python -m opdesk.cli init-owner
  python -m opdesk.cli decide <approval_id> approved|refused
  python -m opdesk.cli close-session <run_id> "<reason>"
"""
import sys

from . import owner
from .service import Operator


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a:
        print(__doc__)
        return 2
    op = Operator()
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
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
