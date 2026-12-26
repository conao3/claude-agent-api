import unittest
from pathlib import Path
from unittest.mock import patch

from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    TextBlock,
    ToolPermissionContext,
)
from fastapi.testclient import TestClient
from graphql import build_schema, lexicographic_sort_schema, print_schema

from claude_agent_api.schema import schema
from claude_agent_api.server import create_app

SUBSCRIPTION = """
subscription {
  sendMessage(sessionId:"saved", prompt:"test") {
    __typename
    ... on PermissionRequest { requestId type sessionId toolName input }
    ... on AssistantMessage { message }
    ... on ResultMessage { result }
  }
}
"""


class Turn:
    def __init__(self, *, options):
        self.options = options
        assert options.resume == "saved"
        assert options.include_partial_messages

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def query(self, prompt):
        assert prompt == "test"

    async def receive_response(self):
        decision = await self.options.can_use_tool(
            "Read", {"path": "a"}, ToolPermissionContext()
        )
        if decision.behavior == "allow":
            assert decision.updated_input == {"path": "a"}
        else:
            assert decision.message == "private"
        yield AssistantMessage(
            content=[TextBlock(text=decision.behavior)], model="fake"
        )
        yield ResultMessage(
            subtype="success",
            duration_ms=1,
            duration_api_ms=1,
            is_error=False,
            num_turns=1,
            session_id="saved",
            result="ok",
        )
        raise AssertionError("read after terminal event")


class ContractTests(unittest.TestCase):
    def test_schema(self):
        expected = build_schema(
            (Path(__file__).parents[2] / "schema.graphql").read_text()
        )
        self.assertEqual(
            print_schema(lexicographic_sort_schema(schema._schema)),
            print_schema(lexicographic_sort_schema(expected)),
        )

    @patch("claude_agent_api.client.ClaudeSDKClient", Turn)
    @patch("claude_agent_api.client.get_session_info")
    def test_permission_round_trip(self, lookup):
        with (
            TestClient(create_app()) as client,
            client.websocket_connect(
                "/graphql", subprotocols=["graphql-transport-ws"]
            ) as ws,
        ):

            def execute(query):
                return client.post(
                    "/graphql", json={"query": "mutation {" + query + "}"}
                ).json()

            def code(response):
                return response["errors"][0]["extensions"]["code"]

            def subscribe():
                ws.send_json(
                    {"type": "subscribe", "id": "s", "payload": {"query": SUBSCRIPTION}}
                )

            def event():
                frame = ws.receive_json()
                self.assertEqual(frame["type"], "next", frame)
                return frame["payload"]["data"]["sendMessage"]

            ws.send_json({"type": "connection_init"})
            self.assertEqual(ws.receive_json()["type"], "connection_ack")
            subscribe()
            failure = ws.receive_json()
            self.assertEqual(failure["type"], "error", failure)
            self.assertEqual(
                failure["payload"][0]["extensions"]["code"], "SESSION_NOT_FOUND"
            )
            resume = 'resumeSession(sessionId:"saved"){sessionId}'
            lookup.return_value = None
            self.assertEqual(code(execute(resume)), "SESSION_NOT_FOUND")
            lookup.return_value = object()
            self.assertEqual(
                execute(resume)["data"]["resumeSession"], {"sessionId": "saved"}
            )
            for allow in ("true", "false", None):
                subscribe()
                request = event()
                request_id = request.pop("requestId")
                self.assertEqual(
                    request,
                    {
                        "__typename": "PermissionRequest",
                        "type": "permission_request",
                        "sessionId": "saved",
                        "toolName": "Read",
                        "input": '{"path":"a"}',
                    },
                )
                self.assertEqual(code(execute(resume)), "SESSION_BUSY")
                respond = f'respondPermission(requestId:"{request_id}",allow:{allow or "true"},reason:"private")'
                if allow is None:
                    ws.send_json({"type": "complete", "id": "s"})
                    ws.send_json({"type": "ping"})
                    self.assertEqual(ws.receive_json()["type"], "pong")
                else:
                    self.assertEqual(
                        execute(respond)["data"], {"respondPermission": True}
                    )
                    self.assertEqual(
                        event(),
                        {
                            "__typename": "AssistantMessage",
                            "message": "allow" if allow == "true" else "deny",
                        },
                    )
                    self.assertEqual(
                        event(), {"__typename": "ResultMessage", "result": "ok"}
                    )
                    self.assertEqual(ws.receive_json()["type"], "complete")
                self.assertEqual(code(execute(respond)), "PERMISSION_NOT_FOUND")
