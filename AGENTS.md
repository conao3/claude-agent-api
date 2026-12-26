# AGENTS.md

Run `nix flake check` and the TypeScript and Python checks in `.github/workflows/ci.yml` before committing.

## Installation

Install the GraphQL server for Bun with `npm install claude-agent-api`.
Install the Python client and server with `uv add claude-agent-api` or `pip install claude-agent-api`.

Both servers bind to `127.0.0.1` by default. Set `CLAUDE_AGENT_API_HOST=0.0.0.0` only when access from other machines is intended. Neither server authenticates callers.

## Release

Run `gh workflow run release.yml --ref master -f version_bump=patch` from the repository root.
Choose `minor` or `major` for a larger bump. The workflow updates both packages together, pushes the commit and tag, publishes to npm and PyPI via OIDC, and creates a GitHub Release.
