import asyncio
import json
import math
import os
from collections.abc import AsyncGenerator
from contextlib import aclosing
from uuid import uuid4

from claude_agent_sdk import AssistantMessage as SDKAssistantMessage
from claude_agent_sdk import (
    CanUseTool,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    StreamEvent,
    TextBlock,
    get_session_info,
)
from claude_agent_sdk import Message as SDKMessage
from claude_agent_sdk import ResultMessage as SDKResultMessage
from claude_agent_sdk import SystemMessage as SDKSystemMessage
from claude_agent_sdk import UserMessage as SDKUserMessage

from .models import (
    AssistantMessage,
    CompactBoundaryMessage,
    Message,
    PartialAssistantMessage,
    PermissionRequest,
    PromptResult,
    ResultMessage,
    SessionResult,
    SystemMessage,
    UserMessage,
    UserMessageReplay,
)

DEFAULT_MODEL = "claude-sonnet-4-5-20250929"


class AgentOperationError(RuntimeError):
    def __init__(self, message: str, code: str = "AGENT_ERROR") -> None:
        super().__init__(message)
        self.code = code


def _require(value: str, field: str) -> None:
    if not value.strip():
        raise AgentOperationError(f"{field} must not be blank.", "BAD_USER_INPUT")


def _successful(result: SDKResultMessage | None) -> SDKResultMessage:
    if result is None:
        raise AgentOperationError("The agent returned no result.", "AGENT_NO_RESULT")
    if result.subtype != "success" or result.is_error:
        raise AgentOperationError("The agent reported a failed turn.")
    return result


def _text(message: SDKAssistantMessage) -> str:
    return "".join(
        block.text for block in message.content if isinstance(block, TextBlock)
    )


class ClaudeAgentClient:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        cli_path: str | None = None,
        *,
        timeout: float | None = None,
    ) -> None:
        if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("timeout must be a positive, finite number of seconds")
        self.model = model
        self.cli_path = cli_path
        self.timeout = timeout
        self._sessions: dict[str, str] = {}
        self._busy: set[str] = set()
        self._pending: dict[str, asyncio.Future[tuple[bool, str | None]]] = {}

    async def _turn(
        self, prompt: str, options: ClaudeAgentOptions
    ) -> AsyncGenerator[SDKMessage]:
        # Scope each SDK client to one turn. A later HTTP/WS task resumes using
        # the SDK session ID rather than inheriting a live client from this task.
        async with ClaudeSDKClient(options=options) as client:
            await client.query(prompt)
            async for msg in client.receive_response():
                if isinstance(msg, SDKResultMessage):
                    break
                yield msg
            else:
                return
        # Release the process before publishing the terminal event.
        yield msg

    async def _events(
        self,
        prompt: str,
        model: str,
        *,
        session_id: str | None = None,
        can_use_tool: CanUseTool | None = None,
    ) -> AsyncGenerator[SDKMessage]:
        options = ClaudeAgentOptions(
            model=model,
            cli_path=self.cli_path,
            resume=session_id,
            include_partial_messages=session_id is not None,
            can_use_tool=can_use_tool,
        )
        loop = asyncio.get_running_loop()
        deadline = None if self.timeout is None else loop.time() + self.timeout
        try:
            async with aclosing(self._turn(prompt, options)) as turn:
                while True:
                    try:
                        # Don't leave the caller's task under our timeout while
                        # it consumes a yielded message.
                        async with asyncio.timeout_at(deadline):
                            msg = await anext(turn)
                    except StopAsyncIteration:
                        return
                    yield msg
        except TimeoutError as exc:
            raise AgentOperationError(
                "The agent request timed out.", "AGENT_TIMEOUT"
            ) from exc
        except Exception as exc:
            # The SDK also raises bare exceptions, such as for control requests.
            raise AgentOperationError("The agent request failed.") from exc

    async def create_session(self, model: str | None = None) -> SessionResult:
        session_model = model or self.model
        result = await self.run_prompt("hi", session_model)
        self._sessions[result.session_id] = session_model
        return SessionResult(session_id=result.session_id)

    async def run_prompt(self, prompt: str, model: str | None = None) -> PromptResult:
        _require(prompt, "prompt")
        result: SDKResultMessage | None = None
        parts: list[str] = []
        async with aclosing(self._events(prompt, model or self.model)) as events:
            async for msg in events:
                if isinstance(msg, SDKAssistantMessage):
                    parts.append(_text(msg))
                elif isinstance(msg, SDKResultMessage):
                    result = msg
                    break
        complete = _successful(result)
        return PromptResult(
            result=complete.result if complete.result is not None else "".join(parts),
            session_id=complete.session_id,
            total_cost_usd=complete.total_cost_usd or 0.0,
            duration_ms=complete.duration_ms,
        )

    def _check_session(self, session_id: str) -> None:
        _require(session_id, "sessionId")
        if session_id in self._busy:
            raise AgentOperationError(
                "This session already has an active turn.", "SESSION_BUSY"
            )

    async def resume_session(self, session_id: str) -> SessionResult:
        self._check_session(session_id)
        if session_id not in self._sessions:
            try:
                info = await asyncio.to_thread(
                    get_session_info, session_id, directory=os.getcwd()
                )
            except Exception as exc:
                raise AgentOperationError("The agent request failed.") from exc
            if info is None:
                raise AgentOperationError("Session not found.", "SESSION_NOT_FOUND")
            self._check_session(session_id)
            self._sessions.setdefault(session_id, self.model)
        return SessionResult(session_id=session_id)

    def respond_permission(
        self, request_id: str, allow: bool, reason: str | None = None
    ) -> bool:
        _require(request_id, "requestId")
        decision = self._pending.pop(request_id, None)
        if decision is None or decision.done():
            raise AgentOperationError(
                "Permission request not found.", "PERMISSION_NOT_FOUND"
            )
        decision.set_result((allow, reason))
        return True

    async def send_message(
        self, session_id: str, prompt: str
    ) -> AsyncGenerator[Message]:
        _require(prompt, "prompt")
        self._check_session(session_id)
        model = self._sessions.get(session_id)
        if model is None:
            raise AgentOperationError("Session not found.", "SESSION_NOT_FOUND")

        # Keep SDK context entry and exit in one task. Permission callbacks
        # must reach the consumer even while receive_response is blocked.
        queue: asyncio.Queue[Message | Exception] = asyncio.Queue(maxsize=1)
        requests: set[str] = set()

        async def ask(tool_name, tool_input, context):
            request_id = str(uuid4())
            decision = asyncio.get_running_loop().create_future()
            self._pending[request_id] = decision
            requests.add(request_id)
            try:
                await queue.put(
                    PermissionRequest(
                        request_id=request_id,
                        session_id=session_id,
                        tool_name=tool_name,
                        input=json.dumps(
                            tool_input, ensure_ascii=False, separators=(",", ":")
                        ),
                    )
                )
                allow, reason = await decision
                if allow:
                    return PermissionResultAllow(updated_input=tool_input)
                return PermissionResultDeny(message=reason or "Permission denied.")
            finally:
                self._pending.pop(request_id, None)
                requests.discard(request_id)

        async def produce():
            try:
                async with aclosing(
                    self._events(prompt, model, session_id=session_id, can_use_tool=ask)
                ) as events:
                    async for msg in events:
                        event = self._to_message(msg, session_id)
                        if event is not None:
                            await queue.put(event)
                        if isinstance(msg, SDKResultMessage):
                            return
                    _successful(None)
            except Exception as exc:  # noqa: BLE001 - Forward producer failures to the stream.
                await queue.put(exc)

        self._busy.add(session_id)
        producer = asyncio.create_task(produce())
        try:
            while True:
                item = await queue.get()
                if isinstance(item, Exception):
                    raise item
                if isinstance(item, ResultMessage):
                    break
                yield item
        finally:
            for request_id in requests:
                decision = self._pending.pop(request_id, None)
                if decision is not None and not decision.done():
                    decision.set_result((False, None))
            producer.cancel()
            try:
                await asyncio.gather(producer, return_exceptions=True)
            finally:
                self._busy.discard(session_id)
        yield item

    @staticmethod
    def _to_message(msg: SDKMessage, session_id: str) -> Message | None:
        if isinstance(msg, SDKAssistantMessage):
            return AssistantMessage(
                type="assistant",
                uuid=msg.uuid or str(uuid4()),
                session_id=session_id,
                parent_tool_use_id=msg.parent_tool_use_id,
                message=_text(msg),
            )
        if isinstance(msg, SDKUserMessage):
            if msg.uuid and msg.origin is not None:
                return UserMessageReplay(
                    type="user",
                    uuid=msg.uuid,
                    session_id=session_id,
                    parent_tool_use_id=msg.parent_tool_use_id,
                )
            return UserMessage(
                type="user",
                uuid=msg.uuid,
                session_id=session_id,
                parent_tool_use_id=msg.parent_tool_use_id,
            )
        if isinstance(msg, SDKResultMessage):
            return ResultMessage(
                type="result",
                subtype=msg.subtype,
                uuid=msg.uuid or str(uuid4()),
                session_id=msg.session_id,
                duration_ms=msg.duration_ms,
                duration_api_ms=msg.duration_api_ms,
                is_error=msg.is_error,
                num_turns=msg.num_turns,
                total_cost_usd=msg.total_cost_usd or 0.0,
                result=msg.result
                if msg.subtype == "success" and not msg.is_error
                else None,
            )
        if isinstance(msg, StreamEvent):
            return PartialAssistantMessage(
                type="stream_event",
                uuid=msg.uuid,
                session_id=msg.session_id,
                parent_tool_use_id=msg.parent_tool_use_id,
            )
        if isinstance(msg, SDKSystemMessage):
            uuid = msg.data.get("uuid")
            actual_id = msg.data.get("session_id")
            fields = {
                "uuid": uuid if isinstance(uuid, str) else str(uuid4()),
                "session_id": actual_id if isinstance(actual_id, str) else session_id,
            }
            if msg.subtype == "compact_boundary":
                return CompactBoundaryMessage(
                    type="system", subtype="compact_boundary", **fields
                )
            return SystemMessage(type="system", subtype=msg.subtype, **fields)
        return None

    async def close(self) -> None:
        # Active streams own their process; callers must close them before
        # discarding their client, just as the GraphQL and CLI entry points do.
        self._sessions.clear()
