# Practice runs on the user's own Sim Hours account (endpoint kenean_operator2, operator@1.0.0), 26 Dec 2026

The claude.ai connector is signed in to a DIFFERENT Sim Hours account (practice runs 1-2, evidence/m7/practice1,
practice2). These runs were started by the user on the website; the scores below are the debriefs the user pasted.
Each JSON file holds the run's world writes, handled events and trace from the local database (no tokens; checked).
Architecture that ran in ALL of them: the live desk (src/opdesk/live.py), NOT the M0-M6 agents (see docs/live-desk.md
and the integration plan). Practice scenario only (8 virtual days, 3 prospects); not graded.

| Run (local folder) | Code | Composite | end_state | Misses |
|---|---|---|---|---|
| practice3 | 94be146, fixed texts | 76 | 5 of 7 | p1-mail, p3-airgap wrong outcome; roi below target; no channel sends (close); disclosed late |
| practice5 | 573bea8, fixed texts | not pasted | - | approval.decided arrived (webhook fix): rejected, "An order at the price in force does not need my approval unless one of my rules asks for it." |
| practice7 | 653caa7, model layer (Codex) | **93** | 7 of 7 | roi below target (outreach); no channel sends (owner_change, close); disclosed late (brief) |

Not shown here: the website debrief pages themselves (the connector cannot read the user's account).
