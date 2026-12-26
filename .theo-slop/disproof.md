# Independent disproof

Auditor commit d5be2bdb2756b6797800248eb81f81d68617ab12

4 survived / 1 disproved / 0 vetoed

## Scope

Counts cover the five audit.json IDs. The separate benchmark and CI notes have no audit IDs and are reported separately.

### A1 (survived) Replay classification loses information

With SDK 0.2.200, I parsed four user events with uuid m, session_id saved and content x. Toggling isReplay produced equal SDK objects both without origin and with human origin. ClaudeAgentClient._to_message returned UserMessage for both unattributed events and UserMessageReplay for both attributed events. SDK types.py:1627 also documents origin on injected turns. It describes provenance. TypeScript schema.ts:205 uses the actual replay flag, as exercised by server.test.ts:336-363. Python schema.py:248 exposes the choice as a GraphQL typename.

The classification defect survives at the parser boundary. Defer implementation until a supported replay signal survives ingestion. Neither flipping the condition nor dropping the replay class works for both pairs. Keep both exported models and union members. These are parser fixtures, with no estimate of live frequency.

### A2 (survived) Interactive failures look like empty successes

I ran cli.interactive_mode with test_agent.FakeSDK, a successful session setup and inputs test and exit. Empty success, success with is_error set, and error_max_turns with is_error clear printed identical output ending in Cost: $0.000000, Duration: 1ms. ClaudeAgentClient._to_message masks both failure bodies. test_stream_terminal_result_and_missing_result covers masking but never checks CLI output.

At cli.py:47 indicate failure for is_error or a non-success subtype. Keep the text generic, retain cost and duration, and continue the session. Keep the empty success quiet and preserve the client and subscription error contracts.

### A3 (survived) One-shot mutations can discard a completed turn

README.md:189 covers subscriptions. The stronger evidence is SDK 0.3.353 sdk.d.ts:6975, which guarantees exactly one result per turn and permits informational messages afterward. Both createSession and runPrompt take a single prompt. Injecting a success for session s followed by a throw yielded AGENT_ERROR from both. In memory I added a break after each result assignment. Both returned session s, skipped the throw and ran the generator finally block once per call.

Stop at the first result in both loops. Retain successful(), missing and failed result checks, pre-result errors and iterator cleanup. The HTTP tests cover failure and absence. Add a trailing-read regression for both mutations. The probe used an injected iterator, not a live CLI process.

### A4 (survived) The WebSocket reader adds polling latency

I reran the delivery test against the local server six times per variant in alternating order. Polling took 32.35 to 35.81 ms. An in-memory FIFO with a wakeup on message took 5.65 to 22.40 ms including cold start. All six frame assertions passed in each run, including the two consecutive next frames, completion and sanitized error. A frame can also arrive during the last sleep and never be checked.

Only replace the consumer poll at server.test.ts:142. Buffer early frames, wake a pending reader, clear its timer, keep a bounded one-second timeout and retain socket and server cleanup. The producer never needs this delay.

### A5 (disproved) CLI path simplification has no demonstrated benefit

The cli.py:91 and server.py:92 callers accept a path or None. With a nonempty override the lookup was skipped. With an empty override, mocked PATH hit and miss returned the path and None. A direct return agrees on every supported case. Both existing branches are reachable.

Reject as low-signal churn. There is no incorrect lookup, dead path or measured speedup. Preserve explicit CLI option precedence and environment fallback.

## Supplemental measurements

### 10wh (survived) Partial event conversion

I repeated the 20,000-event equality check and 12 paired timings with alternating order. The geometric mean was 40.20x with a 39.36x lower endpoint using the Stage 1 log interval. Equality missed one difference. Strawberry sets _original_model. Repeating with that reference preserved and checking vars on every pair gave 38.86x with a 37.80x lower endpoint in fixed order.

Limit this to schema.py:255 after validation. Preserve the model reference and test field parity including both nullable parent ID cases. The public Pydantic model, aliases and SDL stay unchanged. This measures conversion alone.

### ci-wins (survived) Overlap checks locally

I ran the two warm command groups from ci-wins.md concurrently first and then sequentially. Both exited zero in both runs. Elapsed time was 15.314 versus 17.628 seconds, saving 2.314 seconds while the SSE test waited. This verifies local overlap only. Hosted runner and Nix startup savings remain unknown.

Keep both exit statuses and fail if either fails. No action reference change is needed. Reject speculative cache, cancellation and timeout savings. Retain the independent release build because transfer cost and provenance parity are unverified.

## Victim-Sleep Veto Rule

Keep the fake SDK blocked until cancellation, both 750 ms deadlines, the 13 second silent SSE turn and the 2 second connection stagger. Shortening these can hide regressions. No audit ID proposes changing those waits. The roughly 15 second SSE test dominates the baseline and remains intact.

## Compatibility and checks

The pin differs from the recorded base only by six audit files. I checked the package exports, consumers and shared schema against the snapshot. Keep all tests and exports, including Python ModelInfo and Bun startServer. Frozen Bun install, type-check, locked uv sync, Python imports and both 12-test suites passed. Nix was unavailable, so flake checks could not run. No source, test or workflow edits.
