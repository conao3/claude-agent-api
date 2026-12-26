# CI execution audit

Base 3c96e43107bb68e359509a9cb0c3fa61d5375a85. One measured opportunity. Times are local wall seconds, excluding runner queue wait. No workflow changes.

## Overlap Python checks with Bun tests

In ci.yml the check job completes Bun tests before starting Python. After the frozen Bun install and type check, run these two independent commands concurrently in one development shell. Wait for both and propagate either failure.

```sh
(cd typescript && bun run test)
(cd python && uv sync --locked && uv run --locked python -c "import claude_agent_api.server, claude_agent_api.cli" && uv run --locked python -m unittest discover -s tests)
```

One warm comparison with subprocess timers on Linux measured 17.227684 s sequentially and 15.261423 s concurrently. Both succeeded. **1.966261 s saved** on this VM. The comparison excludes Nix startup and uses installed dependencies. The SSE regression test stays silent for 13 s on two connections staggered by 2 s, leaving time for Python to finish. Repeat on hosted runners before predicting production savings.

## Other checks

- CI lacks explicit dependency caches, concurrency and timeout-minutes. Consider caches keyed by OS, architecture and lockfiles for Bun and uv, cancellation of superseded PR runs grouped by PR number, and a timeout based on historical cold builds. No savings assigned without restore costs, overlap frequency or hung-run data. Neither workflow forces --max-jobs 1.
- release.yml already serializes releases and bounds each job. Both check and publish-pypi build Python distributions. Three local uv build runs with a temporary output directory cost 0.440745, 0.377109 and 0.379206 s. Removing one saves only 0.379206 s at the median before artifact transfer. The publishing job rebuilds from the tag. Preserve this boundary pending evidence of net savings and provenance parity.
- No action references change. No actions.lock refresh needed.
