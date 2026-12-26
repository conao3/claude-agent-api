from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Annotated

import strawberry
from graphql import GraphQLError
from strawberry.types import Info

from .client import DEFAULT_MODEL, AgentOperationError, ClaudeAgentClient
from .models import (
    AssistantMessage as AssistantMessageModel,
)
from .models import (
    CompactBoundaryMessage as CompactBoundaryMessageModel,
)
from .models import (
    PartialAssistantMessage as PartialAssistantMessageModel,
)
from .models import PermissionRequest as PermissionRequestModel
from .models import (
    PromptResult as PromptResultModel,
)
from .models import (
    ResultMessage as ResultMessageModel,
)
from .models import (
    SessionResult as SessionResultModel,
)
from .models import (
    SystemMessage as SystemMessageModel,
)
from .models import (
    UserMessage as UserMessageModel,
)
from .models import (
    UserMessageReplay as UserMessageReplayModel,
)


def _client(info: Info) -> ClaudeAgentClient:
    return info.context["agent"]


def _graphql_error(exc: Exception) -> GraphQLError:
    if isinstance(exc, AgentOperationError):
        return GraphQLError(str(exc), extensions={"code": exc.code})
    return GraphQLError("The agent request failed.", extensions={"code": "AGENT_ERROR"})


@strawberry.experimental.pydantic.type(model=SessionResultModel)
class SessionResult:
    session_id: strawberry.auto


@strawberry.experimental.pydantic.type(model=PromptResultModel)
class PromptResult:
    result: strawberry.auto
    session_id: strawberry.auto
    total_cost_usd: strawberry.auto
    duration_ms: strawberry.auto


@strawberry.experimental.pydantic.type(model=AssistantMessageModel)
class AssistantMessage:
    type: str
    uuid: strawberry.auto
    session_id: strawberry.auto
    parent_tool_use_id: strawberry.auto
    message: strawberry.auto


@strawberry.experimental.pydantic.type(model=UserMessageModel)
class UserMessage:
    type: str
    uuid: strawberry.auto
    session_id: strawberry.auto
    parent_tool_use_id: strawberry.auto


@strawberry.experimental.pydantic.type(model=UserMessageReplayModel)
class UserMessageReplay:
    type: str
    uuid: strawberry.auto
    session_id: strawberry.auto
    parent_tool_use_id: strawberry.auto


@strawberry.experimental.pydantic.type(model=ResultMessageModel)
class ResultMessage:
    type: str
    subtype: str
    uuid: strawberry.auto
    session_id: strawberry.auto
    duration_ms: strawberry.auto
    duration_api_ms: strawberry.auto
    is_error: strawberry.auto
    num_turns: strawberry.auto
    total_cost_usd: strawberry.auto
    result: strawberry.auto


@strawberry.experimental.pydantic.type(model=SystemMessageModel)
class SystemMessage:
    type: str
    subtype: str
    uuid: strawberry.auto
    session_id: strawberry.auto


@strawberry.experimental.pydantic.type(model=PartialAssistantMessageModel)
class PartialAssistantMessage:
    type: str
    uuid: strawberry.auto
    session_id: strawberry.auto
    parent_tool_use_id: strawberry.auto


def _partial_message(message: PartialAssistantMessageModel) -> PartialAssistantMessage:
    # Stream events are already validated. Preserve Strawberry's model reference.
    event = PartialAssistantMessage(
        type=message.type,
        uuid=message.uuid,
        session_id=message.session_id,
        parent_tool_use_id=message.parent_tool_use_id,
    )
    event._original_model = message
    return event


@strawberry.experimental.pydantic.type(model=CompactBoundaryMessageModel)
class CompactBoundaryMessage:
    type: str
    subtype: str
    uuid: strawberry.auto
    session_id: strawberry.auto


@strawberry.experimental.pydantic.type(model=PermissionRequestModel)
class PermissionRequest:
    type: str
    request_id: strawberry.auto
    session_id: strawberry.auto
    tool_name: strawberry.auto
    input: strawberry.auto


Message = Annotated[
    PermissionRequest
    | AssistantMessage
    | UserMessage
    | UserMessageReplay
    | ResultMessage
    | SystemMessage
    | PartialAssistantMessage
    | CompactBoundaryMessage,
    strawberry.union("Message"),
]


@strawberry.type
class ModelInfo:
    value: str
    display_name: str
    description: str


@strawberry.type
class Query:
    @strawberry.field
    def supported_models(self) -> list[ModelInfo]:
        return [
            ModelInfo(
                value=DEFAULT_MODEL,
                display_name="Claude Sonnet 4.5",
                description="Most intelligent model",
            ),
            ModelInfo(
                value="claude-opus-4-5-20251101",
                display_name="Claude Opus 4.5",
                description="Most capable model",
            ),
            ModelInfo(
                value="claude-3-5-haiku-20241022",
                display_name="Claude 3.5 Haiku",
                description="Fastest model",
            ),
        ]

    @strawberry.field
    async def hello(self, name: str | None = strawberry.UNSET) -> str:
        return f"hello {name or 'world'}"


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def resume_session(self, info: Info, session_id: str) -> SessionResult:
        try:
            return SessionResult.from_pydantic(
                await _client(info).resume_session(session_id)
            )
        except AgentOperationError as exc:
            raise _graphql_error(exc) from None

    @strawberry.mutation
    def respond_permission(
        self,
        info: Info,
        request_id: str,
        allow: bool,
        reason: str | None = strawberry.UNSET,
    ) -> bool:
        try:
            return _client(info).respond_permission(request_id, allow, reason or None)
        except AgentOperationError as exc:
            raise _graphql_error(exc) from None

    @strawberry.mutation
    async def create_session(
        self, info: Info, model: str | None = strawberry.UNSET
    ) -> SessionResult:
        try:
            result = await _client(info).create_session(model)
            return SessionResult.from_pydantic(result)
        except Exception as exc:  # noqa: BLE001 - Do not expose raw SDK errors over GraphQL.
            raise _graphql_error(exc) from None

    @strawberry.mutation
    async def run_prompt(
        self, info: Info, prompt: str, model: str | None = strawberry.UNSET
    ) -> PromptResult:
        try:
            result = await _client(info).run_prompt(prompt, model)
            return PromptResult.from_pydantic(result)
        except Exception as exc:  # noqa: BLE001 - Do not expose raw SDK errors over GraphQL.
            raise _graphql_error(exc) from None


class StreamError(GraphQLError):
    """A terminal error raised by a subscription source."""


@strawberry.type
class Subscription:
    @strawberry.subscription
    async def send_message(
        self, info: Info, session_id: str, prompt: str
    ) -> AsyncGenerator[Message]:
        try:
            async with aclosing(
                _client(info).send_message(session_id, prompt)
            ) as messages:
                async for message in messages:
                    if isinstance(message, PermissionRequestModel):
                        yield PermissionRequest.from_pydantic(message)
                    elif isinstance(message, AssistantMessageModel):
                        yield AssistantMessage.from_pydantic(message)
                    elif isinstance(message, UserMessageModel):
                        yield UserMessage.from_pydantic(message)
                    elif isinstance(message, UserMessageReplayModel):
                        yield UserMessageReplay.from_pydantic(message)
                    elif isinstance(message, ResultMessageModel):
                        yield ResultMessage.from_pydantic(message)
                    elif isinstance(message, SystemMessageModel):
                        yield SystemMessage.from_pydantic(message)
                    elif isinstance(message, PartialAssistantMessageModel):
                        yield _partial_message(message)
                    elif isinstance(message, CompactBoundaryMessageModel):
                        yield CompactBoundaryMessage.from_pydantic(message)
        except Exception as exc:  # noqa: BLE001 - Do not expose raw SDK errors over GraphQL.
            error = _graphql_error(exc)
            raise StreamError(error.message, extensions=error.extensions) from None


schema = strawberry.Schema(query=Query, mutation=Mutation, subscription=Subscription)
