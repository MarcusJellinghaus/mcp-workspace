# review-plan review log 1

## Round 1 — 2027-01-01

**Findings**:

`pr_info/steps/step_1.md:26` — MEDIUM — `_resolve_traffic_log_dir` is specified only as "today's get_traffic_log_dir body", which calls `_load_config()` and would cache "off" for an unreadable config. Nothing in WHAT or ALGORITHM says it must call `_read_config()` and raise `_ConfigUnreadableError` on `None`, which `summary.md` and the `get_traffic_log_dir` line both assume.

**Decisions**:

tasks

- In pr_info/steps/step_1.md (around line 26), update the WHAT and ALGORITHM description of `_resolve_traffic_log_dir` so it is not just today's `get_traffic_log_dir` body using `_load_config()`: it must call `_read_config()` and raise `_ConfigUnreadableError` when that returns `None`, so an unreadable config is not cached as "off". Keep it consistent with `summary.md` and the `get_traffic_log_dir` line.

**Changes**:

applied
applied

## Round 2 — 2027-01-01

**Findings**:

`pr_info/steps/summary.md:25` — low — An unusable `traffic_log_dir` is re-read on every request because `expanduser()` raising is not cached. The issue says only a failed read or parse of the config is retried. Either cache this case as "off" in `_resolve_traffic_log_dir` (step_1), or keep it as an accepted deviation (today's code does not cache this exception either).

**Decisions**:

dismiss

**Changes**:

dismiss
