# Monthly OS Review

Last updated: 2026-11-02

Run monthly, or after major model or tooling changes, to keep Heartbeat lean
and true. Log each run in [logs/OS_REVIEW_LOG.md](./logs/OS_REVIEW_LOG.md).

```bash
"$HEARTBEAT_HOME/scripts/monthly_os_review.sh"
```

## Checklist

### Structure

- [ ] `scripts/self_test.sh` passes, including the root-doc budget and
      freshness warnings — act on every warning or record why not.
- [ ] `scripts/install_runtime_links.sh --check` passes.
- [ ] No new root doc was added where an existing one could have been edited.
- [ ] [CURRENT_STATE.md](./CURRENT_STATE.md) is present tense; history moved to
      [CHRONOLOGY.md](./CHRONOLOGY.md).

### Runtimes And Agents

- [ ] Any runtime upgraded since last review? Re-run its row of the smoke test
      in [AGENT_MAINTENANCE.md](./AGENT_MAINTENANCE.md).
- [ ] Run `scripts/agent_upstream_check.sh`; update the catalog snapshot and
      regenerate [AGENT_CATALOG_INDEX.md](./AGENT_CATALOG_INDEX.md) if changed.
- [ ] Does [AGENT_STRATEGY.md](./AGENT_STRATEGY.md) still match how work is
      actually delegated?

### Behavior

- [ ] Run [HEARTBEAT_EVAL_PACK.md](./HEARTBEAT_EVAL_PACK.md) (at least the
      minimum healthy standard).
- [ ] Was drift detection used when it should have been? Did limit handoffs
      follow platform signals?

### Knowledge And Backlog

- [ ] Promote or close entries in [SESSION_LEARNINGS.md](./SESSION_LEARNINGS.md).
- [ ] Update [RECURRING_PROBLEMS.md](./RECURRING_PROBLEMS.md) statuses.
- [ ] Remove done items from [IMPROVEMENTS.md](./IMPROVEMENTS.md).

### Portfolio

- [ ] Every active project's brief is current; paused projects are marked.
- [ ] Each project still has its handoff pack (the self-test checks presence,
      not quality — skim one or two `SESSION_SAVE.md` files).

## Output

Review date, files changed, eval scenarios run, compatibility result, next
three Heartbeat improvements, then commit.
