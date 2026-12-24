# migrations

The schema is applied by numbered migrations defined in `src/opdesk/db.py` (`MIGRATIONS`), recorded in the
`schema_migrations` table of the application database. They are kept in Python, not .sql files here, so the runtime
never reads files outside its data folder (M0 correction 1, `paths.runtime_open`).

| Version | Milestone | Content |
|---|---|---|
| 001_m1_core | M1 | request claims and conflicts, sessions and held sessions, inbox, jobs, workflows, node runs, drafts, approvals, notices, local test effects, memory records, stops, runtime state, trace steps |
