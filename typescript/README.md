# claude-agent-api

Install the GraphQL server with `npm install claude-agent-api`. Run this example with Bun.

```ts
import { startServer } from "claude-agent-api";

startServer({ hostname: "127.0.0.1", port: 4000 });
```

The server accepts HTTP and WebSocket requests at `/graphql`. It does not authenticate callers. Keep it local.
See the [project README](https://github.com/conao3/claude-agent-api#authentication) for SDK authentication and API examples.
