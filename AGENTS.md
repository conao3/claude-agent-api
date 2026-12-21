# AGENTS.md

Run `nix flake check` and the TypeScript and Python checks in `.github/workflows/ci.yml` before committing.

## Installation

Install the GraphQL server for Bun with `npm install claude-agent-api`.
Install the Python client and server with `uv add claude-agent-api` or `pip install claude-agent-api`.

## Release

Run `gh workflow run release.yml --ref master -f version_bump=patch` from the repository root.
Choose `minor` or `major` for a larger bump. The workflow updates both packages together, pushes the commit and tag, publishes to npm and PyPI via OIDC, and creates a GitHub Release.
