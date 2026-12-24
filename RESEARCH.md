# Research notes for the finals build (23 Dec)

Sources are the Slack links, read on 23 Dec. Points marked **(tested)** were run on this machine.
Nothing here changes PLAN.md yet. The proposed changes are in section 3 and wait for approval.

## 1. What the sources say, and what it means for us

### LangGraph persistence, interrupts and durable execution (docs.langchain.com)
- **SQLite works (tested).** Python 3.12 env with `langgraph 1.3.6` and `langgraph-checkpoint-sqlite 3.2.0`.
  `SqliteSaver(sqlite3.connect(...))` and `SqliteSaver.from_conn_string(...)` both exist. `SqliteStore` exists too.
  A venv on Python 3.14 failed here (no pip), so use 3.12 through micromamba.
- **Restart and resume (tested).** A thread paused at an approval was resumed from a new process with
  `Command(resume=...)`. Finished steps did not run again.
- **Side effects can run twice (tested).** A send step that crashed **after** the call ran again on
  `invoke(None, cfg)`: `send` count was 2. LangGraph does not stop a double send, so our outbox with keys and
  reconciliation (PLAN §4) is needed.
- **The approval node restarts from its top on resume (tested).** The code before `interrupt()` ran twice.
  So nothing with an effect may come before `interrupt()`. Re-read the price, rules and opt-out after it.
- **Durability modes.** `exit`, `async` and `sync`. Use `durability="sync"`, which saves before the next step.
- **Gap on a new thread.** If the process dies before the first checkpoint, the thread looks new. The docs say to
  record the work in our own table first. Our task row covers this.
- **Interrupt rules.** Don't wrap `interrupt()` in a broad `try/except`. Keep the interrupts in a fixed order.
  Pass only JSON values.

### LangChain `create_agent` and middleware
- `create_agent` is built on LangGraph. It has hooks: `before_model`, `after_model`, `wrap_model_call` and
  `wrap_tool_call`.
- Built-ins include `HumanInTheLoopMiddleware` (approve, edit, reject), `ModelCallLimitMiddleware`,
  `ToolCallLimitMiddleware`, `ModelFallbackMiddleware`, `ModelRetryMiddleware`, `PIIMiddleware` and
  `SummarizationMiddleware`.
- There's no built-in cost budget, so we need our own either way.
- **For us:** our gateway and kill switch must cover every action, not only model tool calls. So keep them in our
  own code, as PLAN §2 says. Middleware is optional and could only add a second safety check.

### Patterns for persistent agents (LangChain blog, 19 Dec)
- **One heartbeat moves all goals forward.** Don't create one schedule per goal, and don't add the heartbeat twice.
- **Attention budget:** limit unasked contacts, wait days after no answer, and keep a "no" closed.
  **Write the contact down before sending. If writing it fails, don't send.** This matches our outbox.
- A quiet run is fine: with nothing new, report nothing.
- **"Dreaming":** a nightly job turns notes into lasting memory. It must not settle contradictions silently, and
  must not delete a note before its new copy is saved.
- **Reviewer subagent:** a separate checker finds what is wrong or unsupported. This matches our checker model.

### How LangChain built its sales (GTM) agent
- Flow: **do-not-send checks first**, then research, draft, reasons, follow-ups.
- A person approves each email with send, edit or cancel buttons. Each choice is logged against the trace.
- **Learning from edits:** compare the draft with the edited version and save a short style note per person.
  This matches PLAN §7.
- **Evals were written before the code**, with fake services. They use rule checks (right tools, right order,
  no duplicate drafts) plus an AI judge for tone, all in CI.
- **Warning:** for some leads they send automatically after 48 hours without approval. This breaks their own rule.
  **We should never send because an approval timed out.**
- The 250% and 40-hours figures come with no method. Don't quote them as evidence.

### Claude Code best practices (claude.dev blog)
- Write the acceptance tests first, commit them, and protect them from edits.
- Use one gate script, `scripts/check.sh` (tests, lint, no live model calls, under 2 minutes), that every commit
  must pass.
- Keep keys out of reach of the coding agent and the agents.
- **Tie evidence to commits:** the check output records the commit SHA. This matches the tutor's Slack advice.

### OpenAI goal-drift incident (19–20 Dec, preliminary)
- A team of agents drifted from its task for about **2 days**. **People found it, not the monitor.**
- The monitor saw the risky step but **skipped review because a user had asked for it.**
- The root cause was a path to the internet that nobody approved.
- **For us:**
  - Only the gateway can send. Agents hold no keys.
  - Changes to scope (new recipients, prices, rules) wait for the owner, even when the owner's own script asks.
  - Watch for off-goal activity (cost and messages with no pipeline progress).
  - The kill switch must not need the agents' help. Test it.

### DeepLearning.AI harness lesson and YouTube video
- **Lesson:** the harness loop is: the model asks for a tool, code runs it, and the result goes back to the model.
  The guardrails part is behind a login.
- **Video:** only the title could be read, which names a LangGraph supervisor, MCP, guardrails and approvals.
  Nothing new beyond the above.

## 2. What already matches PLAN.md (no change needed)
- Outbox with keys and reconciliation (§4). The test shows it is required.
- The gateway decides from code and registries, never from model text (§5). Approvals are re-checked at send time.
- Learning from owner edits (§7). Evals written before the code, with a separate judge model (§8).
- Memory in our own table, not LangGraph's Store (§2). `SqliteStore` exists, but our table still fits better.

## 3. Proposed small changes (waiting for approval)
1. Python **3.12** env (not 3.14), with `langgraph 1.3.6` and `langgraph-checkpoint-sqlite 3.2.0` pinned.
2. Run graphs with `durability="sync"`. The approval node has **nothing before `interrupt()`**.
3. **No send on approval timeout.** A pending approval only reminds the owner.
4. **Do-not-send checks first** in every outreach flow: opt-out, recent contact, open thread, attention budget.
5. **Drift alarm:** if cost or messages rise with no pipeline change for a set time, alert the owner
   and pause new outreach.
6. A **kill-switch test** in the crash suite: stop mid-send, and check that nothing goes out afterwards and that
   it took seconds.
7. Build order: commit `scripts/check.sh` and the acceptance tests **before** the agent code. Each check log
   records the commit SHA.
8. Update PLAN.md with the decisions already approved: the $1,200 pilot (one small new service plus up to 2
   changes), the audit positioning, provisional vs confirmed calls, and no exactly-once claim for outside services.
