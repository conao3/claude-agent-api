<p align="center"><img src="docs/assets/banner.png" alt="claude-agent-api: GraphQL server and Python client for running Claude agents over HTTP and WebSocket" width="880"></p>

<p align="center"><strong>GraphQL server and Python client for running Claude agents over HTTP and WebSocket</strong></p>

<p align="center"><a href="https://github.com/conao3/claude-agent-api/actions/workflows/ci.yml"><img src="https://github.com/conao3/claude-agent-api/actions/workflows/ci.yml/badge.svg?branch=master" alt="CI"></a> <a href="LICENSE"><img src="https://img.shields.io/github/license/conao3/claude-agent-api" alt="License"></a> <a href="https://github.com/conao3/claude-agent-api/stargazers"><img src="https://img.shields.io/github/stars/conao3/claude-agent-api?style=flat" alt="GitHub stars"></a></p>

<p align="center"><a href="#setup">Setup</a> | <a href="#development">Development</a> | <a href="#api">API</a> | <a href="#scripts">Scripts</a></p>

<h1>claude-agent-api</h1>

GraphQL server and Python client for Claude Agent API.

**TypeScript Server:** Built with Bun, GraphQL Yoga, and Pothos. Uses the Claude Agent SDK with WebSocket subscriptions for streaming responses.

**Python:** Standalone GraphQL server and local SDK client with Pydantic response models.

## Installation

Install the GraphQL server for Bun with `npm install claude-agent-api`.
Install the Python client and server with `uv add claude-agent-api` or `pip install claude-agent-api`.

## Setup

```bash
nix develop
make ts-install
```

### Authentication

Choose one of the following authentication methods:

#### Option 1: Use Claude Code Max Plan (Recommended)

Authenticate with your Claude Pro or Max plan subscription:

```bash
claude login
```

**Important**: Make sure `ANTHROPIC_API_KEY` environment variable is **not** set. If it's set, Claude Code will use the API key instead of your subscription, resulting in API usage charges.

```bash
# Check if ANTHROPIC_API_KEY is set
env | grep ANTHROPIC_API_KEY

# If set, unset it
unset ANTHROPIC_API_KEY
```

#### Option 2: Use Anthropic API Key

Set the `ANTHROPIC_API_KEY` environment variable:

```bash
export ANTHROPIC_API_KEY=your-api-key-here
```

Get your API key from https://console.anthropic.com/settings/keys

## Development

```bash
make ts-dev
```

Server runs on:

- HTTP: http://localhost:4000/graphql
- WebSocket: ws://localhost:4000/graphql (subprotocol: `graphql-transport-ws`)

Both servers bind to `127.0.0.1` by default. To listen on all IPv4 interfaces, set `CLAUDE_AGENT_API_HOST=0.0.0.0` before starting either server. These development servers do not authenticate callers. Only enable network access on a trusted network or behind an appropriate access boundary.

Both servers expose `GET /health` with HTTP 200 and `{"status":"ok"}`. This is a liveness check only: it does not start the SDK, check credentials, or make an agent request.

## API

### Queries

#### hello

Simple greeting query.

```graphql
query {
  hello(name: "Claude")
}
```

#### supportedModels

Get list of supported Claude models.

```graphql
query {
  supportedModels {
    value
    displayName
    description
  }
}
```

### Mutations

#### createSession

Create a new session. Its later turns use the same model.

```graphql
mutation {
  createSession(model: "claude-sonnet-4-5-20250929") {
    sessionId
  }
}
```

#### resumeSession

Register a saved SDK conversation in the server's current project before calling `sendMessage`. This lookup sends no prompt. Sessions created on this server keep their model. Sessions loaded from disk use the server default. An unknown ID returns `SESSION_NOT_FOUND`. Only one turn per session can run at once. Starting another turn or resuming an active session returns `SESSION_BUSY`.

```graphql
mutation {
  resumeSession(sessionId: "saved-session-id") {
    sessionId
  }
}
```

#### respondPermission

When the SDK asks to use a tool, `sendMessage` emits a `PermissionRequest` with a unique `requestId`, a tool name and JSON-encoded input. Review the input before approving it. Send a separate mutation to the same server while keeping the subscription open. An approval applies once to the original input. A denial passes the optional reason to the SDK.

```graphql
mutation {
  respondPermission(
    requestId: "request-id"
    allow: false
    reason: "Private file"
  )
}
```

The mutation returns `true` for an accepted decision. Unknown, duplicate and expired IDs return `PERMISSION_NOT_FOUND`. Closing the stream invalidates its pending requests. Only expose these unauthenticated servers to trusted callers who may inspect tool inputs and approve actions.

#### runPrompt

Execute a prompt and get the result (non-streaming).

**Arguments:**

- `prompt` (required): The prompt to execute
- `model` (optional): Claude model to use (default: `claude-sonnet-4-5-20250929`)

**Start a new session:**

```graphql
mutation {
  runPrompt(prompt: "Remember this number: 42") {
    result
    sessionId
    totalCostUsd
    durationMs
  }
}
```

### Subscriptions (WebSocket)

#### sendMessage

Send a message and receive streaming responses.

**Arguments:**

- `sessionId` (required): Session ID from createSession or resumeSession
- `prompt` (required): The prompt to send

**Returns:** Union type of:

- `AssistantMessage` - Assistant responses
- `UserMessage` / `UserMessageReplay` - User messages
- `PermissionRequest` - Tool approval required
- `ResultMessage` - Final result with cost and duration
- `SystemMessage` - System messages
- `PartialAssistantMessage` - Streaming partial messages
- `CompactBoundaryMessage` - Conversation compaction boundary

Both servers implement the [shared schema](schema.graphql). Events arrive in order through the first `ResultMessage`, followed by completion. A failed turn has `isError: true` and a null result. An SDK exception or missing terminal result ends the subscription with an error frame carrying `AGENT_ERROR` or `AGENT_NO_RESULT`. Blank prompts and IDs return `BAD_USER_INPUT`. Complete the subscription or close its WebSocket to stop a turn.

**Example:**

```graphql
subscription {
  sendMessage(
    sessionId: "session-id-from-create"
    prompt: "List files in current directory"
  ) {
    __typename
    ... on PermissionRequest {
      type
      sessionId
      requestId
      toolName
      input
    }
    ... on AssistantMessage {
      type
      uuid
      sessionId
      parentToolUseId
    }
    ... on ResultMessage {
      type
      subtype
      uuid
      sessionId
      durationMs
      durationApiMs
      isError
      numTurns
      totalCostUsd
      result
    }
    ... on SystemMessage {
      type
      subtype
      uuid
      sessionId
    }
  }
}
```

## Usage Flow

### Option 1: Using runPrompt (Non-streaming)

Simple request/response pattern:

```graphql
mutation {
  runPrompt(prompt: "List files in current directory") {
    result
    sessionId
    totalCostUsd
    durationMs
  }
}
```

To continue a conversation, use the streaming flow below.

### Option 2: Using sendMessage (Streaming via WebSocket)

1. Create a session:

```graphql
mutation {
  createSession {
    sessionId
  }
}
```

2. Send messages via WebSocket subscription:

```graphql
subscription {
  sendMessage(
    sessionId: "your-session-id"
    prompt: "Remember this number: 42"
  ) {
    __typename
    ... on ResultMessage {
      type
      subtype
      result
      totalCostUsd
      durationMs
    }
    ... on AssistantMessage {
      type
      uuid
      sessionId
    }
  }
}
```

3. Continue the conversation with the same sessionId:

```graphql
subscription {
  sendMessage(
    sessionId: "your-session-id"
    prompt: "What number did I ask you to remember?"
  ) {
    __typename
    ... on ResultMessage {
      type
      subtype
      result
      totalCostUsd
      durationMs
    }
    ... on AssistantMessage {
      type
      uuid
      sessionId
    }
  }
}
```

## Message Types

The `sendMessage` subscription returns a union of the following message types:

### AssistantMessage

Fields: `type`, `uuid`, `sessionId`, `parentToolUseId`

### UserMessage / UserMessageReplay

Fields: `type`, `uuid`, `sessionId`, `parentToolUseId`

### ResultMessage

Fields: `type`, `subtype`, `uuid`, `sessionId`, `durationMs`, `durationApiMs`, `isError`, `numTurns`, `totalCostUsd`, `result`

Contains the final result of the conversation turn.

### SystemMessage

Fields: `type`, `subtype`, `uuid`, `sessionId`

### PartialAssistantMessage

Fields: `type`, `uuid`, `sessionId`, `parentToolUseId`

Streaming partial messages during response generation.

### CompactBoundaryMessage

Fields: `type`, `subtype`, `uuid`, `sessionId`

## Scripts

### TypeScript Server

- `bun run dev` - Start development server with watch mode
- `bun run start` - Start production server
- `bun run type-check` - Run TypeScript type checking
- `bun run test` - Run synthetic HTTP and WebSocket tests (no agent credentials needed)

### Python

The Python package provides both a GraphQL server and a CLI client, using Claude Agent SDK directly. All use Pydantic models for type-safe API interactions.

**Note:** Python implementation is standalone and does not depend on the TypeScript server.

#### Installation

```bash
make python-sync
```

This installs `claude-agent-sdk` which includes the Claude Code CLI automatically.

#### GraphQL Server

Start a Python GraphQL server using Claude Agent SDK:

```bash
make python-server
```

Server runs on:

- HTTP: http://localhost:4001/graphql
- WebSocket: ws://localhost:4001/graphql (subprotocol: `graphql-transport-ws`)

Or run directly:

```bash
uv run claude-agent-server
```

#### CLI Client Usage

1. **Single prompt (non-streaming):**

```bash
uv run claude-agent-api prompt "List files in current directory"
```

2. **Interactive mode** (retains the session for subsequent prompts in the same process):

```bash
uv run claude-agent-api --timeout 60 interactive
```

Run the `uv` commands from the `python` directory. The optional timeout is in seconds per turn. Requests are not automatically retried: they may already have executed or changed the conversation when a connection fails or a timeout expires.

Or using Make:

```bash
make python-run ARGS='prompt "hello"'
make python-run ARGS='interactive'
```

#### Python API

```python
from contextlib import aclosing
from claude_agent_api import ClaudeAgentClient, AssistantMessage, PermissionRequest, ResultMessage

client = ClaudeAgentClient(timeout=60)

result = await client.run_prompt("Hello, Claude!")
print(result.result)
print(result.session_id)
print(result.total_cost_usd)

session = await client.create_session()
async with aclosing(client.send_message(session.session_id, "What is 2+2?")) as messages:
    async for message in messages:
        if isinstance(message, AssistantMessage):
            print(message.message)
        elif isinstance(message, PermissionRequest):
            client.respond_permission(message.request_id, False, "No tools needed")
        elif isinstance(message, ResultMessage):
            print(f"Cost: ${message.total_cost_usd}")

await client.close()
```

Responses are validated with Pydantic. Wrap a stream in `aclosing` if the consumer can exit early. `AgentOperationError.code` distinguishes a timeout (`AGENT_TIMEOUT`) from agent failures and invalid input. Run the credential-free Python tests with `make python-test`.

## memo

- ref: https://github.com/anthropics/claude-agent-sdk-python/blob/main/src/claude_agent_sdk/_internal/transport/subprocess_cli.py

## Release

Run `gh workflow run release.yml --ref master -f version_bump=patch` from the repository root.
Choose `minor` or `major` for a larger bump. The workflow updates both packages together, pushes the commit and tag, publishes to npm and PyPI via OIDC, and creates a GitHub Release.
