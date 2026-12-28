<p align="center"><img src="docs/assets/banner.png" alt="claude-agent-api: GraphQL server and Python client for running Claude agents over HTTP and WebSocket" width="880"></p>
<p align="center"><strong>GraphQL server and Python client for running Claude agents over HTTP and WebSocket</strong></p>
<p align="center"><a href="https://github.com/conao3/claude-agent-api/actions/workflows/ci.yml"><img src="https://github.com/conao3/claude-agent-api/actions/workflows/ci.yml/badge.svg?branch=master" alt="CI"></a> <a href="LICENSE"><img src="https://img.shields.io/github/license/conao3/claude-agent-api" alt="License"></a> <a href="https://github.com/conao3/claude-agent-api/stargazers"><img src="https://img.shields.io/github/stars/conao3/claude-agent-api?style=flat" alt="GitHub stars"></a></p>
<p align="center"><a href="#installation">Installation</a> | <a href="#quick-start">Quick Start</a> | <a href="#documentation">Documentation</a> | <a href="#license">License</a></p>

Running Claude agents from remote clients or non-Python services requires a network boundary with streaming support. `claude-agent-api` exposes Claude agents through a shared GraphQL schema (`schema.graphql`) over HTTP (`/graphql`), WebSocket (`graphql-transport-ws`), and a health endpoint (`GET /health`). The repository provides two standalone server implementations: Python (`python/`, built on FastAPI, Strawberry, and `claude-agent-sdk`) and TypeScript (`typescript/`, built on Bun, GraphQL Yoga, and Pothos).

## Installation

Install the Python package (includes the `claude-agent-api` and `claude-agent-server` CLIs) or the npm package:

```bash
pip install claude-agent-api
```

```bash
npm install claude-agent-api
```

## Quick Start

Authenticate with either your Claude Max plan (run `claude login` with `ANTHROPIC_API_KEY` unset) or an API key:

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

Start the Python server:

```bash
claude-agent-server
```

Verify the server is up and send a GraphQL request:

```bash
curl -s http://127.0.0.1:8000/health
```

```bash
curl -s http://127.0.0.1:8000/graphql \
  -H 'Content-Type: application/json' \
  -d '{"query":"{ health { status } }"}'
```

### Implementations

| Directory     | Stack                                   | Transport                                                        |
| ------------- | --------------------------------------- | ---------------------------------------------------------------- |
| `python/`     | FastAPI, Strawberry, `claude-agent-sdk` | HTTP `/graphql`, WebSocket `graphql-transport-ws`, `GET /health` |
| `typescript/` | Bun, GraphQL Yoga, Pothos               | HTTP `/graphql`, WebSocket `graphql-transport-ws`, `GET /health` |

Both implementations conform to the same root `schema.graphql` contract.

## Documentation

Full GraphQL schema details, streaming subscriptions, environment variables, client usage, and development scripts are documented in [docs/api.md](docs/api.md).

## License

Licensed under the Apache License 2.0. See [LICENSE](LICENSE) for details.
