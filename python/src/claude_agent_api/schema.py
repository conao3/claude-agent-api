from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Annotated

import strawberry
from graphql import GraphQLError
from strawberry.types import Info

from .client import AgentOperationError, ClaudeAgentClient
from .models import (
    AssistantMessage as AssistantMessageModel,
)
from .models import (
    CompactBoundaryMessage as CompactBoundaryMessageModel,
)
from .models import (
    PartialAssistantMessage as PartialAssistantMessageModel,
)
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


@strawberry.experimental.pydantic.type(model=CompactBoundaryMessageModel)
class CompactBoundaryMessage:
    type: str
    subtype: str
    uuid: strawberry.auto
    session_id: strawberry.auto


Message = Annotated[
    AssistantMessage
    | UserMessage
    | UserMessageReplay
    | ResultMessage
    | SystemMessage
    | PartialAssistantMessage
    | CompactBoundaryMessage,
    strawberry.union("Message"),
]


@strawberry.type
class Query:
    @strawberry.field
    async def hello(self, name: str | None = None) -> str:
        return f"hello {name or 'world'}"


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def create_session(self, info: Info, model: str | None = None) -> SessionResult:
        try:
            result = await _client(info).create_session(model)
            return SessionResult.from_pydantic(result)
        except Exception as exc:  # noqa: BLE001 - Do not expose raw SDK errors over GraphQL.
            raise _graphql_error(exc) from None

    @strawberry.mutation
    async def run_prompt(self, info: Info, prompt: str, model: str | None = None) -> PromptResult:
        try:
            result = await _client(info).run_prompt(prompt, model)
            return PromptResult.from_pydantic(result)
        except Exception as exc:  # noqa: BLE001 - Do not expose raw SDK errors over GraphQL.
            raise _graphql_error(exc) from None


@strawberry.type
class Subscription:
    @strawberry.subscription
    async def send_message(
        self, info: Info, session_id: str, prompt: str
    ) -> AsyncGenerator[Message]:
        try:
            async with aclosing(_client(info).send_message(session_id, prompt)) as messages:
                async for message in messages:
                    if isinstance(message, AssistantMessageModel):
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
                        yield PartialAssistantMessage.from_pydantic(message)
                    elif isinstance(message, CompactBoundaryMessageModel):
                        yield CompactBoundaryMessage.from_pydantic(message)
        except Exception as exc:  # noqa: BLE001 - Do not expose raw SDK errors over GraphQL.
            raise _graphql_error(exc) from None


schema = strawberry.Schema(query=Query, mutation=Mutation, subscription=Subscription)
