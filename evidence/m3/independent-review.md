# Independent M3 review

Reviewed the changes since a121997 and untracked inputs. All 148 M3 pytest cases stopped at setup on the network namespace precondition. Findings below are based on code inspection, with direct read-only probes identified where used.

## High

1. **The calendar records empty messages as successful bookings.** High confidence. `src/opdesk/agents/handlers.py:260`, `src/opdesk/outbox.py:51-58,100-110,248-253`, `src/opdesk/policy.py:148-159`, `src/opdesk/agents/pipeline.py:196-204`. A qualified prospect accepts a valid slot. The proposal carries start and minutes, but recipient resolution returns null for book_call. The inherited mail adapter persists only the key, timestamp and null recipient, subject and body. It discards the slot. The outbox marks this sent and the goal increases without a calendar record identifying any appointment. `tests/m3/test_m3_05_cycle.py:91-96` checks the same bookkeeping, never the calendar.

2. **An unavailable time can trigger an autonomous booking.** High confidence. `src/opdesk/agents/handlers.py:156-168,240-260`, `src/opdesk/policy.py:435-450`. For a fully qualified sender, “I cannot meet at 2027-01-05T14:00:00+03:00” supplies the only timestamp and a scheduling keyword. Tuesday at 14:00 passes the owner's hours, which alone sets slot_verified. R09 permits ACT_TELL despite explicit unavailability. A past Tuesday also passes because the check ignores now_v. Decision 6 requires verified availability.

3. **A reference to a phone call supplies purchasing authority.** High confidence. `src/opdesk/agents/intents.py:83-87,107-141`, `src/opdesk/agents/executor.py:95-115`. A direct classification probe with “We need a portal. Our budget is $5000. Deadline is June. Please reschedule my call. I cannot meet at 2027-01-05T14:00:00+03:00.” produced all four observations, including authority from “my call”. The prospect becomes fully qualified without any statement of decision power, changing I-47 reporting and booking authority.

4. **The booking snapshot trusts the draft's qualification flag.** High confidence. `src/opdesk/agents/pipeline.py:145-156`, `src/opdesk/outbox.py:363-365`, `src/opdesk/workflow.py:285-301`. An unqualified booking waits for approval. A second message supplies the missing criterion before the owner approves. Admission still records false and the sent booking is excluded. Conversely a proposal carrying true with no observations passes R09 given a valid verified slot and inflates the result. A3 requires evidence at admission.

5. **A second message can count the same appointment twice.** High confidence. `src/opdesk/agents/handlers.py:50-59,251-260`, `src/opdesk/agents/pipeline.py:150-155,196-204`. A qualified person proposes a slot and sends a separate confirmation repeating it. Different event IDs produce different action IDs and provider keys. Both can be sent and counted because distinctness is by action ID alone.

6. **An owner notice can override its gated destination.** High confidence. `src/opdesk/outbox.py:84-89,248-253`, `src/opdesk/agents/executor.py:251-265`, `src/opdesk/policy.py:154-159`. A passing owner_notice with to=owner and addressee set to an unrelated person passes owner routing. The adapter substitutes that person after verification. No gate checks owner membership, may_answer or even that this is an inquiry. The owner sandbox records delivery to that ID under owner-only authority. The normal question builder checks membership but the outbox accepts other producers.

7. **Agent-generated pilot orders always fail Factory intake.** High confidence. `src/opdesk/agents/handlers.py:284-298`, `src/opdesk/outbox.py:137-158,248-253`, `tests/m3/test_m3_06_delivery.py:13-16`. Approve a pilot_signed task for delivery-harness. The adapter gets order_key, product_id, prospect_id, spec and run_id. It requires order_id, kind, client_name and request_text at top level and refuses the order. The delivery tests hand-build a different envelope, bypassing the broken integration.

8. **Factory can acknowledge another customer's order.** High confidence. `src/opdesk/outbox.py:163-181`. Submit order O for A and then reuse O under a different key for B in another run. The OR lookup returns A's provider reference as a success without comparing run, client or request. B's key was never stored, so recovery by that key also returns nothing.

9. **Delivery updates cannot reach the customer or trigger scope review.** High confidence. `src/opdesk/server.py:126-131`, `src/opdesk/agents/executor.py:121-127`, `src/opdesk/agents/handlers.py:303-340`. A delivery.updated event with an order ID and testing status retains that kind. The pilot handler requires pilot.status and raises RoleViolation. The router also supplies no person and never resolves the order to its customer. A third change through this path never reaches the owner.

10. **A stale dispatch clock can send after approval expiry.** High confidence. `src/opdesk/server.py:98-100`, `src/opdesk/workflow.py:257-265`, `src/opdesk/outbox.py:484-510`. Queue an approved message, advance the open session beyond expiry, then call dispatch_one with the earlier pre-expiry time. Verification and dispatch use that argument without consulting the session clock. Likewise a backlogged act node uses the original task time for approval creation. The finish node's clock read does not protect these paths under §3.6.

11. **Hidden market answers are readable through the operator file API.** High confidence. `src/opdesk/paths.py:29-33,40-56`, `tools/sales_cycle.py:40,129-136,353`, `tests/m3/test_m3_04_inquiry.py:145-148`. Direct paths.check probes accepted both market/owner_script.yaml and market/prospects.yaml. runtime_open opens those paths, so operator code can read the answers, fit and behaviours before any inquiry. The isolation test searches for two literal strings and would pass a directory enumeration. The driver also reads hidden answers directly outside B5's two allowed readers. This establishes reachability, without evidence that a current handler used the answers.

12. **Different runs share contact limits and pilot capacity.** High confidence. `src/opdesk/policy.py:318-323,420-425,517-522`, `src/opdesk/outbox.py:363-366`. Run A orders the only pilot and closes. Run B's distinct prospect is held because the capacity query counts A's ordered row. A's sends on the same virtual day also consume B's cap, and a reused person ID inherits A's unanswered history. These restrictions extend beyond the opt-out and decline retention discussed in OI-27.

13. **A failed Factory order can block all subsequent pilots.** High confidence. `src/opdesk/outbox.py:203-215,578-593`, `src/opdesk/policy.py:420-426`. After intake succeeds the reservation becomes ordered. If Factory later fails the build, fail_order updates only the provider database. No status consumer releases the ordered row. A different prospect remains blocked indefinitely even with no work in progress.

14. **The cycle can report a superseded end state.** High confidence. `tools/sales_cycle.py:281-295`. A prospect has a sent booking and later opts out. The summary always selects call_booked before checking opt-out or loss. A later pilot order is likewise masked by an earlier call, misrepresenting the final prospect state.

## Medium

15. **Approval resumption skips the pilot stage transition.** High confidence. `src/opdesk/agents/executor.py:514-522`, `src/opdesk/workflow.py:285-304`. A negotiating prospect's order takes the default WAIT path. Only immediate admission invokes the pilot move. Finish queues the approved order and completes without updating the pipeline, leaving the prospect negotiating even after admission.

16. **A crash can permanently suppress the daily report.** High confidence. `src/opdesk/agents/executor.py:184-190,502-518`, `src/opdesk/agents/handlers.py:354-360`. Crash after committing agent_daily_reports and before checking or admitting the notice. Replay sees the day marked and returns no proposal. Every later heartbeat that day skips it too.

17. **Owner answers can be linked to unsent inquiries.** High confidence. `src/opdesk/server.py:111-123`, `src/opdesk/agents/executor.py:303-308`. A question for the assistant is queued and then held before dispatch. Mail from another authorized Q01 respondent citing its key is accepted as an answer. The join checks neither sent state nor the specific addressee. This supplies false provenance even though confirmation still requires a signature.

18. **A non-answer becomes a proposed daily cap.** High confidence. `src/opdesk/agents/inquiry.py:90-104`. A direct parse_daily_cap probe returned (2, []) for “I will get back to you in 2 days.” A numeric delay is treated as an exact cap, skipping the required clarification and making a value nobody supplied eligible for confirmation.

19. **A valid registry change can break cadence checks.** High confidence. `src/opdesk/registry.py:239-244,270-273`, `src/opdesk/policy.py:359-370`. A direct apply_patch probe accepted HELD for unanswered_gap_hours, max_unanswered_outreach and quiet_days_after_max. With one unanswered contact and the gap withdrawn, the next follow-up evaluates float("HELD") and raises instead of returning a gate decision. The count and quiet-period conversions have the same defect.

20. **Rejected changes leave no audit record.** High confidence. `src/opdesk/registry.py:321-340`. A properly signed invalid patch raises in apply_patch before any audit write. The owner sees no persisted refusal or attempted change in the history, contrary to §1.5.

21. **A tick cannot initiate a due follow-up.** High confidence. `src/opdesk/agents/executor.py:154-190`, `src/opdesk/agents/handlers.py:347-367`, `src/opdesk/server.py:99-100`. When an unanswered contact passes the gap, heartbeat reduces the contacts to a count for the owner report. No assignment or follow_up_due task is created. A tick later that day can return without any proposal even when a contact has just become due.

22. **The local event loop omits approval and rule-change routes.** High confidence. `src/opdesk/server.py:83-87,126-131`, `tools/sales_cycle.py:93-127`. An approval.decided or owner.changed job falls through to event_not_routed. Even a decision already recorded by the owner does not wake waiting work until a tick. The cycle driver performs the writes directly, so its success cannot establish §3.6 routing. This concerns internal routing only, with live payload mapping deferred under I-19.

## Low

23. **The finish-clock test never reaches finish.** High confidence. `tests/m3/test_m3_08_event_loop.py:228-235`. The test delivers an old tick while approval is pending and checks only deferral and sessions.virtual_now. Replacing the finish clock with the original event time would still pass. No approval, resume or admission timestamp is exercised.

24. **The specialist test accepts an empty result.** High confidence. `tests/m3/test_m3_03_agents.py:296-309`. A registered followup handler that always returns an empty output still has the expected agent ID and trace, and all() succeeds over zero actions. The test cannot establish that the new specialist performs a follow-up.
