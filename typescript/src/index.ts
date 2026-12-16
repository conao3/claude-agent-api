import { createYoga } from "graphql-yoga";
import { makeHandler, handleProtocols } from "graphql-ws/use/bun";
import { schema } from "./schema";

export function startServer(
  options: { schema?: typeof schema; port?: number; hostname?: string } = {},
) {
  const endpoint = "/graphql";
  const activeSchema = options.schema ?? schema;
  const yoga = createYoga({ schema: activeSchema, graphqlEndpoint: endpoint });
  return Bun.serve({
    port: options.port ?? 4000,
    hostname: options.hostname,
    websocket: makeHandler({
      schema: activeSchema,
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
