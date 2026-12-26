import asyncio
import threading
import unittest
from collections import deque
from contextlib import aclosing
from io import StringIO
from unittest.mock import patch

from claude_agent_api import AgentOperationError, ClaudeAgentClient
from claude_agent_api.cli import interactive_mode
from claude_agent_api.models import PartialAssistantMessage as PartialModel
from claude_agent_api.schema import PartialAssistantMessage, _partial_message
from claude_agent_api.server import create_app
from claude_agent_sdk import AssistantMessage as SDKAssistant
from claude_agent_sdk import ResultMessage as SDKResult
from claude_agent_sdk import StreamEvent, TextBlock
from claude_agent_sdk import SystemMessage as SDKSystem
from fastapi.testclient import TestClient


def result(*, failed=False, text="synthetic", subtype="success"):
    return SDKResult(
        subtype=subtype,
        duration_ms=1,
        duration_api_ms=1,
        is_error=failed,
        num_turns=1,
        session_id="synthetic-session",
        result=text,
    )


class FakeSDK:
    def __init__(self, *plans):
        self.plans = deque(plans)
        self.options = []
        self.prompts = []
        self.exits = 0
        self.waiting = threading.Event()
        self.closed = threading.Event()

    def __call__(self, *, options):
        fixture = self
        fixture.options.append(options)
        plan = fixture.plans.popleft()

        class Turn:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_exc):
                fixture.exits += 1
                fixture.closed.set()

            async def query(self, prompt):
                fixture.prompts.append(prompt)

            async def receive_response(self):
                for event in plan:
                    if event == "wait":
                        fixture.waiting.set()
                        await asyncio.Future()
                    elif isinstance(event, Exception):
                        raise event
                    else:
                        yield event

        return Turn()


class ClientTests(unittest.IsolatedAsyncioTestCase):
    def test_partial_message_matches_strawberry_conversion(self):
        for parent in (None, "tool"):
            model = PartialModel(
                type="stream_event",
                uuid="event",
                session_id="session",
                parent_tool_use_id=parent,
            )
            event = _partial_message(model)
            self.assertEqual(
                vars(event), vars(PartialAssistantMessage.from_pydantic(model))
            )
            self.assertIs(event._original_model, model)

    async def test_interactive_failures_are_visible_and_session_continues(self):
        sdk = FakeSDK(
            [result()],
            [result(failed=True, text="private")],
            [result(subtype="error_max_turns", text="private")],
            [result(text="")],
            [result(text="done")],
        )
        with (
            patch("claude_agent_api.client.ClaudeSDKClient", sdk),
            patch(
                "builtins.input", side_effect=["one", "two", "three", "four", "exit"]
            ),
            patch("sys.stdout", new_callable=StringIO) as output,
        ):
            await interactive_mode(ClaudeAgentClient())
        text = output.getvalue()
        self.assertEqual(text.count("Error: The agent request failed."), 2)
        self.assertNotIn("private", text)
        self.assertEqual(text.count("Cost: $0.000000, Duration: 1ms"), 4)
        self.assertEqual(text.count("Result:"), 1)
        self.assertIn("Result: done", text)

    async def test_result_fallback_and_missing_or_failed_terminal_events(self):
        sdk = FakeSDK(
            [
                SDKAssistant(content=[TextBlock(text="fallback")], model="fake"),
                result(text=None),
            ],
            [],
            [result(failed=True)],
        )
        with patch("claude_agent_api.client.ClaudeSDKClient", sdk):
            client = ClaudeAgentClient()
            answer = await client.run_prompt("test")
            self.assertEqual((answer.result, answer.total_cost_usd), ("fallback", 0.0))
            for code in ("AGENT_NO_RESULT", "AGENT_ERROR"):
                with self.assertRaises(AgentOperationError) as caught:
                    await client.run_prompt("test")
                self.assertEqual(caught.exception.code, code)
        self.assertEqual(sdk.exits, 3)

    async def test_stream_terminal_result_and_missing_result(self):
        sdk = FakeSDK([result()], [], [result(failed=True), result()])
        with patch("claude_agent_api.client.ClaudeSDKClient", sdk):
            client = ClaudeAgentClient()
            session = await client.create_session()
            with self.assertRaises(AgentOperationError) as caught:
                await anext(client.send_message(session.session_id, "missing"))
            self.assertEqual(caught.exception.code, "AGENT_NO_RESULT")
            events = [
                item async for item in client.send_message(session.session_id, "failed")
            ]
            self.assertEqual(len(events), 1)
            self.assertTrue(events[0].is_error)
            self.assertIsNone(events[0].result)
            self.assertEqual(sdk.exits, 3)

    async def test_timeout_closes_client_without_retry(self):
        sdk = FakeSDK(["wait"])
        with patch("claude_agent_api.client.ClaudeSDKClient", sdk):
            with self.assertRaises(AgentOperationError) as caught:
                await ClaudeAgentClient(timeout=0.05).run_prompt("test")
            self.assertEqual(caught.exception.code, "AGENT_TIMEOUT")
        self.assertEqual(sdk.prompts, ["test"])
        self.assertEqual(sdk.exits, 1)
        for invalid in (0, -1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                ClaudeAgentClient(timeout=invalid)

    async def test_untyped_sdk_errors_become_agent_errors(self):
        # The SDK raises a bare Exception when a control request fails or times out.
        failure = Exception("Control request timeout: initialize")
        sdk = FakeSDK([failure], [result()], [failure])
        with patch("claude_agent_api.client.ClaudeSDKClient", sdk):
            client = ClaudeAgentClient()
            with self.assertRaises(AgentOperationError) as caught:
                await client.run_prompt("test")
            self.assertEqual(caught.exception.code, "AGENT_ERROR")
            self.assertIs(caught.exception.__cause__, failure)
            session = await client.create_session()
            async with aclosing(
                client.send_message(session.session_id, "test")
            ) as stream:
                with self.assertRaises(AgentOperationError) as caught:
                    await anext(stream)
            self.assertEqual(caught.exception.code, "AGENT_ERROR")
        self.assertEqual(sdk.exits, 3)

    async def test_early_close_releases_session_and_uses_original_model(self):
        sdk = FakeSDK(
            [result()],
            [SDKSystem(subtype="compact_boundary", data={}), "wait"],
            [
                StreamEvent(uuid="event", session_id="synthetic-session", event={}),
                result(),
            ],
        )
        with patch("claude_agent_api.client.ClaudeSDKClient", sdk):
            client = ClaudeAgentClient()
            session = await client.create_session("fake-model")
            async with aclosing(
                client.send_message(session.session_id, "first")
            ) as stream:
                event = await anext(stream)
                self.assertEqual(event.session_id, session.session_id)
                async with aclosing(
                    client.send_message(session.session_id, "overlap")
                ) as overlap:
                    with self.assertRaises(AgentOperationError) as caught:
                        await anext(overlap)
                    self.assertEqual(caught.exception.code, "SESSION_BUSY")
            self.assertEqual(sdk.exits, 2)
            async with aclosing(
                client.send_message(session.session_id, "again")
            ) as stream:
                messages = [message async for message in stream]
            self.assertEqual(
                [item.type for item in messages], ["stream_event", "result"]
            )
            self.assertEqual(sdk.options[2].resume, session.session_id)
            self.assertEqual(sdk.options[2].model, "fake-model")
            await client.close()
            async with aclosing(
                client.send_message(session.session_id, "closed")
            ) as stream:
                with self.assertRaises(AgentOperationError) as caught:
                    await anext(stream)
                self.assertEqual(caught.exception.code, "SESSION_NOT_FOUND")


class EntryPointTests(unittest.TestCase):
    def test_http_health_and_sanitized_graphql_errors(self):
        fake = FakeSDK([RuntimeError("synthetic private SDK detail")])
        with (
            patch("claude_agent_api.client.ClaudeSDKClient", fake),
            TestClient(create_app()) as client,
        ):
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
            self.assertFalse(fake.prompts)
            empty = client.post(
                "/graphql",
                json={"query": 'mutation { runPrompt(prompt: "  ") { result } }'},
            )
            self.assertEqual(
                empty.json()["errors"][0]["extensions"]["code"], "BAD_USER_INPUT"
            )
            self.assertFalse(fake.prompts)
            failed = client.post(
                "/graphql",
                json={
                    "query": 'mutation { runPrompt(prompt: "synthetic") { result } }'
                },
            )
            self.assertEqual(
                failed.json()["errors"][0]["extensions"]["code"], "AGENT_ERROR"
            )
            self.assertNotIn("synthetic private", failed.text)
            self.assertEqual(fake.exits, 1)

    def test_websocket_complete_closes_the_pending_sdk_turn(self):
        fake = FakeSDK([result()], [SDKSystem(subtype="init", data={}), "wait"])
        with (
            patch("claude_agent_api.client.ClaudeSDKClient", fake),
            TestClient(create_app()) as client,
        ):
            created = client.post(
                "/graphql", json={"query": "mutation { createSession { sessionId } }"}
            )
            self.assertEqual(
                created.json()["data"]["createSession"]["sessionId"],
                "synthetic-session",
            )
            fake.closed.clear()
            with client.websocket_connect(
                "/graphql", subprotocols=["graphql-transport-ws"]
            ) as socket:
                socket.send_json({"type": "connection_init"})
                self.assertEqual(socket.receive_json()["type"], "connection_ack")
                socket.send_json(
                    {
                        "type": "subscribe",
                        "id": "test",
                        "payload": {
                            "query": 'subscription { sendMessage(sessionId: "synthetic-session", prompt: "test") { __typename } }'
                        },
                    }
                )
                self.assertEqual(
                    socket.receive_json()["payload"]["data"]["sendMessage"][
                        "__typename"
                    ],
                    "SystemMessage",
                )
                self.assertTrue(fake.waiting.wait(1))
                socket.send_json({"type": "complete", "id": "test"})
                self.assertTrue(fake.closed.wait(1))
            self.assertEqual(fake.exits, 2)
