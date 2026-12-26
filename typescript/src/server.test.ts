import { buildSchema, printSchema, lexicographicSortSchema } from "graphql";
import { expect, test } from "bun:test";
import type { SDKMessage } from "@anthropic-ai/claude-agent-sdk";
import { createClient, MessageType, type Message } from "graphql-ws";
import { createAgent } from "./agent";
import { createSchema } from "./schema";
import { startServer } from "./index";

test("binds to loopback unless all interfaces are explicitly requested", async () => {
  const previous = process.env.CLAUDE_AGENT_API_HOST;
  try {
    delete process.env.CLAUDE_AGENT_API_HOST;
    await using local = startServer({ port: 0 });
    expect(local.hostname).toBe("127.0.0.1");

    process.env.CLAUDE_AGENT_API_HOST = "0.0.0.0";
    await using shared = startServer({ port: 0 });
    expect(shared.hostname).toBe("0.0.0.0");
  } finally {
    if (previous === undefined) delete process.env.CLAUDE_AGENT_API_HOST;
    else process.env.CLAUDE_AGENT_API_HOST = previous;
  }
});

const assistant = {
  type: "assistant",
  uuid: "message",
  session_id: "session",
  parent_tool_use_id: null,
  message: { content: [{ type: "text", text: "synthetic" }] },
} as unknown as SDKMessage;
const result = {
  type: "result",
  subtype: "success",
  session_id: "session",
  result: "synthetic",
  total_cost_usd: 0,
  duration_ms: 1,
  is_error: false,
} as SDKMessage;
const subscription =
  'subscription { sendMessage(sessionId:"session", prompt:"synthetic") { __typename ... on AssistantMessage { message } } }';

async function http(server: ReturnType<typeof startServer>, query: string) {
  return (
    await fetch(new URL("/graphql", server.url), {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ query }),
    })
  ).json();
}

function ws(server: ReturnType<typeof startServer>) {
  const url = new URL("/graphql", server.url);
  url.protocol = "ws:";
  return createClient({
    url: url.href,
    webSocketImpl: WebSocket,
    retryAttempts: 0,
    lazyCloseTimeout: 2000,
  });
}

test("one-shot mutations close the iterator at the first result", async () => {
  let closed = 0;
  const agent = createAgent(async function* () {
    try {
      yield result;
      throw new Error("read past the result");
    } finally {
      closed++;
    }
  });
  expect(await agent.createSession({})).toEqual({ sessionId: "session" });
  expect(closed).toBe(1);
  expect(await agent.runPrompt({ prompt: "test" })).toMatchObject({
    sessionId: "session",
    result: "synthetic",
  });
  expect(closed).toBe(2);
});

test("real HTTP server answers health without invoking the SDK and masks failures", async () => {
  let calls = 0;
  const agent = createAgent(async function* ({ prompt }) {
    calls++;
    if (prompt === "error") throw new Error("synthetic private SDK detail");
    if (prompt !== "missing") yield result;
  });
  const server = startServer({
    schema: createSchema(agent),
    hostname: "127.0.0.1",
    port: 0,
  });
  try {
    const response = await fetch(new URL("/health", server.url));
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ status: "ok" });
    expect(calls).toBe(0);

    const empty = await http(
      server,
      'mutation { runPrompt(prompt:"  ") { result } }',
    );
    expect(empty.errors[0].extensions.code).toBe("BAD_USER_INPUT");
    expect(calls).toBe(0);

    const failed = await http(
      server,
      'mutation { runPrompt(prompt:"error") { result } }',
    );
    expect(failed.errors[0].extensions.code).toBe("AGENT_ERROR");
    expect(JSON.stringify(failed)).not.toContain("synthetic private");
    const missing = await http(
      server,
      'mutation { runPrompt(prompt:"missing") { result } }',
    );
    expect(missing.errors[0].extensions.code).toBe("AGENT_NO_RESULT");
    expect(
      await http(server, "mutation { createSession { sessionId } }"),
    ).toEqual({
      data: { createSession: { sessionId: "session" } },
    });
  } finally {
    await server.stop(true);
  }
});

test("WebSocket delivers messages, skips unsupported events, and reports a stream error", async () => {
  let calls = 0;
  const agent = createAgent(
    async function* () {
      yield { type: "synthetic-unsupported" } as unknown as SDKMessage;
      yield assistant;
      if (calls++ === 0) yield result;
      else throw new Error("synthetic private SDK detail");
    },
    async () => true,
  );
  await agent.resumeSession("session");
  const server = startServer({
    schema: createSchema(agent),
    hostname: "127.0.0.1",
    port: 0,
  });
  const url = new URL("/graphql", server.url);
  url.protocol = "ws:";
  const socket = new WebSocket(url, "graphql-transport-ws");
  const incoming: Message[] = [];
  socket.addEventListener("open", () =>
    socket.send(JSON.stringify({ type: "connection_init" })),
  );
  let waiting: ((frame: Message) => void) | undefined;
  socket.addEventListener("message", ({ data }) => {
    const frame = JSON.parse(data);
    if (waiting) waiting(frame);
    else incoming.push(frame);
  });
  async function nextFrame(): Promise<Message> {
    const frame = incoming.shift();
    if (frame) return frame;
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        waiting = undefined;
        reject(new Error("Timed out waiting for WebSocket frame"));
      }, 1000);
      waiting = (message) => {
        clearTimeout(timeout);
        waiting = undefined;
        resolve(message);
      };
    });
  }
  try {
    expect(await nextFrame()).toEqual({ type: MessageType.ConnectionAck });
    const subscribe = (id: string) => {
      socket.send(
        JSON.stringify({
          type: "subscribe",
          id,
          payload: { query: subscription },
        }),
      );
    };
    subscribe("ok");
    expect(await nextFrame()).toMatchObject({
      type: "next",
      id: "ok",
      payload: {
        data: {
          sendMessage: { __typename: "AssistantMessage", message: "synthetic" },
        },
      },
    });
    expect(await nextFrame()).toMatchObject({
      type: "next",
      id: "ok",
      payload: { data: { sendMessage: { __typename: "ResultMessage" } } },
    });
    expect(await nextFrame()).toEqual({ type: MessageType.Complete, id: "ok" });
    subscribe("error");
    expect(await nextFrame()).toMatchObject({ type: "next", id: "error" });
    expect(await nextFrame()).toMatchObject({
      type: "error",
      id: "error",
      payload: [
        {
          message: "The agent request failed.",
          extensions: { code: "AGENT_ERROR" },
        },
      ],
    });
  } finally {
    socket.close();
    await server.stop(true);
  }
});

for (const disconnect of [false, true]) {
  test(
    "WebSocket " +
      (disconnect ? "disconnect" : "complete") +
      " interrupts a pending SDK read",
    async () => {
      const closed = Promise.withResolvers<void>();
      const waiting = Promise.withResolvers<void>();
      const agent = createAgent(
        async function* ({ options }) {
          try {
            yield assistant;
            const signal = options!.abortController!.signal;
            await new Promise<void>((resolve) => {
              signal.addEventListener("abort", () => resolve(), { once: true });
              waiting.resolve();
            });
          } finally {
            closed.resolve();
          }
        },
        async () => true,
      );
      await agent.resumeSession("session");
      const server = startServer({
        schema: createSchema(agent),
        hostname: "127.0.0.1",
        port: 0,
      });
      const client = ws(server);
      try {
        const stream = client.iterate({ query: subscription });
        expect((await stream.next()).done).toBe(false);
        await waiting.promise;
        if (disconnect) await client.dispose();
        else await stream.return!();
        expect(
          await Promise.race([
            closed.promise.then(() => true),
            Bun.sleep(750).then(() => false),
          ]),
        ).toBe(true);
      } finally {
        await client.dispose();
        await server.stop(true);
      }
    },
  );
}

test("WebSocket disconnect interrupts a pending mutation", async () => {
  const started = Promise.withResolvers<void>();
  const aborted = Promise.withResolvers<void>();
  const agent = createAgent(async function* ({ options }) {
    const signal = options!.abortController!.signal;
    await new Promise<void>((resolve) => {
      signal.addEventListener("abort", () => resolve(), { once: true });
      started.resolve();
    });
    aborted.resolve();
  });
  const server = startServer({
    schema: createSchema(agent),
    hostname: "127.0.0.1",
    port: 0,
  });
  const client = ws(server);
  try {
    const pending = client
      .iterate({ query: 'mutation { runPrompt(prompt:"test") { result } }' })
      .next()
      .catch(() => undefined);
    await started.promise;
    client.terminate();
    expect(
      await Promise.race([
        aborted.promise.then(() => true),
        Bun.sleep(750).then(() => false),
      ]),
    ).toBe(true);
    await pending;
  } finally {
    await client.dispose();
    await server.stop(true);
  }
});

test("SSE subscription outlives the default idle timeout of Bun.serve", async () => {
  const agent = createAgent(
    async function* () {
      await Bun.sleep(13_000);
      yield result;
    },
    async () => true,
  );
  await agent.resumeSession("session");
  await agent.resumeSession("second");
  const server = startServer({
    schema: createSchema(agent),
    hostname: "127.0.0.1",
    port: 0,
  });
  // Yoga pings every 0.3 seconds instead of every 12 when NODE_ENV is "test".
  const environment = process.env.NODE_ENV;
  process.env.NODE_ENV = "production";
  try {
    // Bun checks idle sockets every four seconds. Two phases keep one stream
    // clear of the check that coincides with Yoga's 12-second ping.
    const bodies = await Promise.all(
      [0, 2_000].map(async (delay) => {
        await Bun.sleep(delay);
        const response = await fetch(new URL("/graphql", server.url), {
          method: "POST",
          headers: {
            accept: "text/event-stream",
            "content-type": "application/json",
          },
          body: JSON.stringify({
            query: delay
              ? subscription.replace('session"', 'second"')
              : subscription,
          }),
        });
        return response.text();
      }),
    );
    for (const body of bodies)
      expect(body).toContain('"__typename":"ResultMessage"');
  } finally {
    if (environment === undefined) delete process.env.NODE_ENV;
    else process.env.NODE_ENV = environment;
    await server.stop(true);
  }
}, 20_000);

test("sendMessage keeps the session model and identifies user messages", async () => {
  const models: (string | undefined)[] = [];
  const user = { type: "user", uuid: "message", parent_tool_use_id: null };
  const agent = createAgent(async function* ({ prompt, options }) {
    models.push(options!.model);
    if (prompt === "synthetic") {
      yield user as unknown as SDKMessage;
      yield {
        ...user,
        session_id: "session",
        isReplay: true,
      } as unknown as SDKMessage;
    }
    yield result;
  });
  const server = startServer({
    schema: createSchema(agent),
    hostname: "127.0.0.1",
    port: 0,
  });
  const client = ws(server);
  try {
    await http(
      server,
      'mutation { createSession(model:"fake-model") { sessionId } }',
    );
    const messages = [];
    for await (const { data } of client.iterate({
      query: `subscription { sendMessage(sessionId:"session", prompt:"synthetic") {
        __typename
        ... on UserMessage { sessionId }
        ... on UserMessageReplay { sessionId }
      } }`,
    }))
      messages.push(data!.sendMessage);
    expect(messages).toEqual([
      { __typename: "UserMessage", sessionId: "session" },
      { __typename: "UserMessageReplay", sessionId: "session" },
      { __typename: "ResultMessage" },
    ]);
    expect(models).toEqual(["fake-model", "fake-model"]);
  } finally {
    await client.dispose();
    await server.stop(true);
  }
});

test("GraphQL checks origins before HTTP handling and WebSocket negotiation", async () => {
  const trusted = "https://ui.example";
  const server = startServer({
    hostname: "127.0.0.1",
    port: 0,
    allowedOrigins: [trusted],
  });
  try {
    const url = new URL("/graphql?query=%7B__typename%7D", server.url);
    for (const origin of [
      undefined,
      url.origin,
      trusted,
      "https://foreign.example",
      "null",
    ]) {
      const headers = new Headers();
      if (origin !== undefined) headers.set("Origin", origin);
      const denied = origin === "https://foreign.example" || origin === "null";
      const response = await fetch(url, { headers });
      expect(response.status).toBe(denied ? 403 : 200);
      if (denied || origin === trusted)
        expect(response.headers.get("access-control-allow-origin")).toBe(
          denied ? null : trusted,
        );
      // Accepted origins reach the unsupported subprotocol check.
      headers.set("Upgrade", "websocket");
      headers.set("Connection", "Upgrade");
      expect((await fetch(url, { headers })).status).toBe(denied ? 403 : 400);
    }
  } finally {
    await server.stop(true);
  }
});

test("the GraphQL schema matches the shared contract", async () => {
  const expected = buildSchema(
    await Bun.file(new URL("../../schema.graphql", import.meta.url)).text(),
  );
  expect(printSchema(lexicographicSortSchema(createSchema()))).toBe(
    printSchema(lexicographicSortSchema(expected)),
  );
});

test("saved session streams permission requests, decisions and a single terminal event", async () => {
  const decisions: unknown[] = [];
  const agent = createAgent(
    async function* ({ options }) {
      expect(options!.resume).toBe("saved");
      expect(options!.includePartialMessages).toBe(true);
      const decision = await options!.canUseTool!(
        "Read",
        { path: "a" },
        {
          signal: options!.abortController!.signal,
          toolUseID: "tool",
          requestId: "sdk",
        },
      );
      decisions.push(decision);
      yield { ...assistant, session_id: "saved" } as SDKMessage;
      yield { ...result, session_id: "saved" } as SDKMessage;
      throw new Error("read after terminal event");
    },
    async (id) => id === "saved",
  );
  await using server = startServer({ schema: createSchema(agent), port: 0 });
  const client = ws(server);
  const query = `subscription {
    sendMessage(sessionId:"saved", prompt:"test") {
      __typename
      ... on PermissionRequest { requestId type sessionId toolName input }
      ... on AssistantMessage { message }
      ... on ResultMessage { result }
    }
  }`;
  const resume = 'mutation { resumeSession(sessionId:"saved"){sessionId} }';
  try {
    await expect(client.iterate({ query }).next()).rejects.toMatchObject([
      { extensions: { code: "SESSION_NOT_FOUND" } },
    ]);
    expect(
      (await http(server, resume.replace("saved", "missing"))).errors[0]
        .extensions.code,
    ).toBe("SESSION_NOT_FOUND");
    expect((await http(server, resume)).data).toEqual({
      resumeSession: { sessionId: "saved" },
    });
    for (const allow of [true, false, null]) {
      const stream = client.iterate({ query });
      const next = async () => (await stream.next()).value.data.sendMessage;
      const { requestId, ...request } = await next();
      expect(request).toEqual({
        __typename: "PermissionRequest",
        type: "permission_request",
        sessionId: "saved",
        toolName: "Read",
        input: '{"path":"a"}',
      });
      expect((await http(server, resume)).errors[0].extensions.code).toBe(
        "SESSION_BUSY",
      );
      const respond = `mutation { respondPermission(requestId:"${requestId}",allow:${allow ?? true},reason:"private") }`;
      if (allow === null) {
        await stream.return!();
        // A subsequent operation on the same socket follows the complete frame.
        await client.iterate({ query: "{hello}" }).next();
      } else {
        expect((await http(server, respond)).data).toEqual({
          respondPermission: true,
        });
        expect(await next()).toEqual({
          __typename: "AssistantMessage",
          message: "synthetic",
        });
        expect(await next()).toEqual({
          __typename: "ResultMessage",
          result: "synthetic",
        });
        expect((await stream.next()).done).toBe(true);
      }
      expect((await http(server, respond)).errors[0].extensions.code).toBe(
        "PERMISSION_NOT_FOUND",
      );
    }
    expect(decisions).toEqual([
      { behavior: "allow", updatedInput: { path: "a" } },
      { behavior: "deny", message: "private" },
      { behavior: "deny", message: "Permission denied." },
    ]);
  } finally {
    await client.dispose();
  }
});

test("missing results release the session and failed results are terminal", async () => {
  const agent = createAgent(
    async function* ({ prompt }) {
      if (prompt === "missing") return;
      yield { ...result, is_error: true } as SDKMessage;
      yield result;
    },
    async () => true,
  );
  await agent.resumeSession("session");
  await expect(
    agent.sendMessage({ sessionId: "session", prompt: "missing" }).next(),
  ).rejects.toMatchObject({ extensions: { code: "AGENT_NO_RESULT" } });
  await using server = startServer({ schema: createSchema(agent), port: 0 });
  const client = ws(server);
  try {
    const stream = client.iterate({
      query:
        'subscription {sendMessage(sessionId:"session",prompt:"failed"){... on ResultMessage {isError result}}}',
    });
    expect((await stream.next()).value.data.sendMessage).toEqual({
      isError: true,
      result: null,
    });
    expect((await stream.next()).done).toBe(true);
  } finally {
    await client.dispose();
  }
});
