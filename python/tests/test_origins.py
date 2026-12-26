import io
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse

from claude_agent_api import cli, server


class BindTests(unittest.TestCase):
    def test_bind_host(self):
        with patch.dict(os.environ), patch("uvicorn.run") as run:
            os.environ.pop("CLAUDE_AGENT_API_HOST", None)
            server.main()
            run.assert_called_once_with(server.app, host="127.0.0.1", port=4001)

            os.environ["CLAUDE_AGENT_API_HOST"] = "0.0.0.0"
            server.main()
            run.assert_called_with(server.app, host="0.0.0.0", port=4001)


class OriginTests(unittest.TestCase):
    def test_http_and_websocket(self):
        trusted = "https://ui.example"
        with patch.dict(os.environ, CLAUDE_AGENT_API_ALLOWED_ORIGINS=trusted):
            app = server.create_app()
        protocols = ["graphql-transport-ws"]
        with TestClient(app) as client:
            for headers in (
                {},
                {"origin": "http://testserver"},
                {"origin": trusted},
                {
                    "origin": "https://proxy.example",
                    "x-forwarded-host": "proxy.example",
                },
            ):
                response = client.post(
                    "/graphql", headers=headers, json={"query": "{__typename}"}
                )
                self.assertEqual(response.status_code, 200)
                if headers.get("origin") == trusted:
                    self.assertEqual(
                        response.headers["access-control-allow-origin"], trusted
                    )
                with client.websocket_connect(
                    "/graphql", headers=headers, subprotocols=protocols
                ):
                    pass

            for origin in ("https://foreign.example", "null", "http://testserver:9999"):
                headers = {"origin": origin}
                response = client.post("/graphql", headers=headers)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("access-control-allow-origin", response.headers)
                with (
                    self.assertRaises(WebSocketDenialResponse) as denial,
                    client.websocket_connect(
                        "/graphql", headers=headers, subprotocols=protocols
                    ),
                ):
                    self.fail("unexpected upgrade")
                self.assertEqual(denial.exception.status_code, 403)

    def test_message_explains_session_scope(self):
        with (
            patch("sys.argv", ["claude-agent-api", "message", "session", "hello"]),
            patch("sys.stderr", new_callable=io.StringIO) as stderr,
            patch.object(cli, "ClaudeAgentClient") as client,
            self.assertRaises(SystemExit) as error,
        ):
            cli.main()
        self.assertEqual(error.exception.code, 2)
        self.assertIn("across CLI invocations", stderr.getvalue())
        self.assertIn("claude-agent-api interactive", stderr.getvalue())
        client.assert_not_called()
