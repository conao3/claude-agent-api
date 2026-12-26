# Stage 1 audit

Base 3c96e43107bb68e359509a9cb0c3fa61d5375a85. Five findings await independent review. No source, tests or workflows changed. See audit.json for reproduction inputs and checks.

- **A1 Python can invert the user replay type** (python/src/claude_agent_api/client.py:281). Pass a user event with uuid m, session_id saved and message.content x through claude_agent_sdk._internal.message_parser.parse_message, then ClaudeAgentClient._to_message(msg, 'saved'). With isReplay true and no origin it returned UserMessage. With isReplay false and origin.kind human it returned UserMessageReplay.
- **A2 Interactive output hides failed turns** (python/src/claude_agent_api/cli.py:47). Patch ClaudeSDKClient with test_agent.FakeSDK([result()], [result(failed=True)]) and input with test then exit. interactive_mode printed only Cost: $0.000000, Duration: 1ms for that turn. The client correctly suppressed the result body.
- **A3 One-shot operations keep reading after a result** (typescript/src/agent.ts:126). At lines 126 and 145 inject a createAgent async generator yielding a successful result with session_id s followed by a throw. Both createSession({}) and runPrompt({prompt:'x'}) returned AGENT_ERROR. The streaming producer returns on the first result. Python _turn breaks there too.
- **A4 WebSocket frame retrieval polls every 10 ms** (typescript/src/server.test.ts:142). nextFrame checks a buffered array up to 100 times and sleeps on each miss. The listener at lines 135-137 already knows when a frame arrives. This wait runs in the test consumer.
- **A5 CLI discovery repeats the missing-path case** (python/src/claude_agent_api/config.py:10). After the environment override, shutil.which('claude') already returns a path or None. The local truth check and final None duplicate that contract.

## Test disposition

All 24 tests passed in ten consecutive full repetitions (240 executions). No test removal recommended. The two schema checks target distinct implementations. HTTP and WebSocket tests exercise different transport behavior. Cancellation by complete and disconnect uses different paths. The exported Python ModelInfo remains public even though the GraphQL layer defines its own type.

Keep the 750 ms cancellation deadlines and the blocked fake SDK turns. The SSE test needs a silent period across the idle check and a staggered second connection to cover ping timing. Only A4 concerns a consumer polling delay. No victim wait was flagged.

See baseline.json for per-run measurements and api-surface.before.txt for public signatures and SDL. CI estimates and the isolated conversion benchmark are in ci-wins.md and 10wh.md.
