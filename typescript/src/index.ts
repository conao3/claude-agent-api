import { createYoga } from "graphql-yoga";
import { makeHandler, handleProtocols } from "graphql-ws/use/bun";
import { schema } from "./schema";

function isAllowedOrigin(headers: Headers, allowed: Set<string>) {
  const origin = headers.get("origin");
  if (origin === null) return true;
  const match = /^https?:\/\/([^/?#@,\\\s]+)$/i.exec(origin);
  if (!match || !URL.canParse(origin)) return false;
  const host = match[1].toLowerCase();
  return (
    allowed.has(origin) ||
    host === headers.get("host")?.toLowerCase() ||
    host === headers.get("x-forwarded-host")?.split(",")[0].trim().toLowerCase()
  );
}

export function startServer(
  options: {
    schema?: typeof schema;
    port?: number;
    hostname?: string;
    allowedOrigins?: readonly string[];
  } = {},
) {
  const endpoint = "/graphql";
  const activeSchema = options.schema ?? schema;
  const allowed = new Set(
    (
      options.allowedOrigins ??
      process.env.CLAUDE_AGENT_API_ALLOWED_ORIGINS?.split(",") ??
      []
    )
      .map((origin) => origin.trim())
      .filter((origin) => origin && origin !== "*"),
  );
  const yoga = createYoga({
    schema: activeSchema,
    graphqlEndpoint: endpoint,
    cors: allowed.size ? { origin: [...allowed] } : false,
  });
  const connections = new WeakMap<object, AbortController>();
  return Bun.serve({
    port: options.port ?? 4000,
    hostname:
      options.hostname ?? (process.env.CLAUDE_AGENT_API_HOST || "127.0.0.1"),
    websocket: makeHandler({
      schema: activeSchema,
      // graphql-ws only returns subscriptions when a socket closes. The signal
      // also interrupts queries and mutations that are still running.
      context: (connection) => {
        let controller = connections.get(connection);
        if (!controller) {
          controller = new AbortController();
          connections.set(connection, controller);
        }
        return { request: { signal: controller.signal } };
      },
      onClose: (connection) => connections.get(connection)?.abort(),
      onError: (_context, _id, _payload, errors) =>
        errors.map((error) =>
          error.extensions.code
            ? {
                message: error.message,
                extensions: { code: error.extensions.code },
              }
            : { message: error.message, locations: error.locations },
        ),
    }),
    fetch(request, server) {
      const pathname = new URL(request.url).pathname;
      if (request.method === "GET" && pathname === "/health") {
        return Response.json({ status: "ok" });
      }
      if (!isAllowedOrigin(request.headers, allowed))
        return new Response("Forbidden", { status: 403 });
      if (
        pathname === endpoint &&
        request.headers.get("upgrade")?.toLowerCase() === "websocket"
      ) {
        const protocol = handleProtocols(
          request.headers.get("sec-websocket-protocol") ?? "",
        );
        if (!protocol)
          return new Response("Unsupported WebSocket subprotocol", {
            status: 400,
          });
        if (
          server.upgrade(request, {
            headers: { "sec-websocket-protocol": protocol },
          })
        )
          return;
        return new Response("WebSocket upgrade failed", { status: 400 });
      }
      // An agent turn can stay silent for longer than Bun's idle timeout.
      if (pathname === endpoint) server.timeout(request, 0);
      return yoga.fetch(request);
    },
  });
}

if (import.meta.main) {
  const server = startServer();
  console.log(
    "GraphQL server is running on http://localhost:" + server.port + "/graphql",
  );
}
