import {
  query,
  getSessionInfo,
  type CanUseTool,
  type SDKMessage,
  type SDKAssistantMessage,
  type SDKUserMessage,
  type SDKUserMessageReplay,
  type SDKResultMessage,
  type SDKPartialAssistantMessage,
  type SDKCompactBoundaryMessage,
} from "@anthropic-ai/claude-agent-sdk";
import { GraphQLError } from "graphql";

const DEFAULT_MODEL = "claude-sonnet-4-5-20250929";
type OpenQuery = (
  params: Parameters<typeof query>[0],
) => AsyncIterable<SDKMessage>;
type ModelArgs = { model?: string | null };
type SendMessageArgs = { sessionId: string; prompt: string };
export type SystemEvent = Exclude<
  Extract<SDKMessage, { type: "system" }>,
  SDKCompactBoundaryMessage
>;
export type PermissionRequest = {
  type: "permission_request";
  requestId: string;
  sessionId: string;
  toolName: string;
  input: string;
};
export type StreamMessage =
  | PermissionRequest
  | (Omit<SDKAssistantMessage, "message"> & { message: string })
  | (SDKUserMessage & { session_id: string })
  | SDKUserMessageReplay
  | SDKResultMessage
  | SystemEvent
  | SDKPartialAssistantMessage
  | SDKCompactBoundaryMessage;

function error(message: string, code: string): GraphQLError {
  return new GraphQLError(message, { extensions: { code } });
}

function required(value: string, field: string): void {
  if (!value.trim())
    throw error(field + " must not be blank.", "BAD_USER_INPUT");
}

function successful(result: SDKResultMessage | undefined) {
  if (!result) throw error("The agent returned no result.", "AGENT_NO_RESULT");
  if (result.subtype !== "success" || result.is_error) {
    throw error("The agent reported a failed turn.", "AGENT_ERROR");
  }
  return result;
}

function toStreamMessage(
  msg: SDKMessage,
  sessionId: string,
): StreamMessage | undefined {
  switch (msg.type) {
    case "assistant":
      return {
        ...msg,
        message: msg.message.content
          .filter((block) => block.type === "text")
          .map((block) => block.text)
          .join(""),
      };
    case "user":
      return { ...msg, session_id: msg.session_id ?? sessionId };
    case "result":
    case "stream_event":
    case "system":
      return msg;
  }
}

export function createAgent(
  openQuery: OpenQuery = query,
  lookup: (id: string) => Promise<unknown> = (id) =>
    getSessionInfo(id, { dir: process.cwd() }),
) {
  const sessionModels = new Map<string, string>();

  async function* messages(
    prompt: string,
    options: NonNullable<Parameters<typeof query>[0]["options"]>,
    controller: AbortController,
    requestSignal?: AbortSignal,
  ): AsyncGenerator<SDKMessage> {
    const abort = () => controller.abort();
    requestSignal?.addEventListener("abort", abort, { once: true });
    if (requestSignal?.aborted) abort();
    try {
      if (controller.signal.aborted) return;
      // for-await calls return() when its consumer exits early. Abort also
      // wakes an SDK read already waiting when a WebSocket closes.
      for await (const msg of openQuery({
        prompt,
        options: { ...options, abortController: controller },
      })) {
        if (controller.signal.aborted) break;
        yield msg;
      }
    } catch {
      if (!controller.signal.aborted) {
        throw error("The agent request failed.", "AGENT_ERROR");
      }
    } finally {
      requestSignal?.removeEventListener("abort", abort);
    }
  }

  async function createSession(args: ModelArgs, signal?: AbortSignal) {
    const model = args.model || DEFAULT_MODEL;
    let result: SDKResultMessage | undefined;
    for await (const msg of messages(
      "hi",
      { model },
      new AbortController(),
      signal,
    )) {
      if (msg.type === "result") {
        result = msg;
        break;
      }
    }
    const sessionId = successful(result).session_id;
    sessionModels.set(sessionId, model);
    return { sessionId };
  }

  async function runPrompt(
    args: ModelArgs & { prompt: string },
    signal?: AbortSignal,
  ) {
    required(args.prompt, "prompt");
    let result: SDKResultMessage | undefined;
    for await (const msg of messages(
      args.prompt,
      { model: args.model || DEFAULT_MODEL },
      new AbortController(),
      signal,
    )) {
      if (msg.type === "result") {
        result = msg;
        break;
      }
    }
    const complete = successful(result);
    return {
      result: complete.result,
      sessionId: complete.session_id,
      totalCostUsd: complete.total_cost_usd,
      durationMs: complete.duration_ms,
    };
  }

  const busy = new Set<string>();
  const pending = new Map<
    string,
    (allow: boolean, reason?: string | null) => void
  >();

  function checkSession(sessionId: string) {
    required(sessionId, "sessionId");
    if (busy.has(sessionId))
      throw error("This session already has an active turn.", "SESSION_BUSY");
  }

  async function resumeSession(sessionId: string) {
    checkSession(sessionId);
    if (!sessionModels.has(sessionId)) {
      let info;
      try {
        info = await lookup(sessionId);
      } catch {
        throw error("The agent request failed.", "AGENT_ERROR");
      }
      if (!info) throw error("Session not found.", "SESSION_NOT_FOUND");
      checkSession(sessionId);
      if (!sessionModels.has(sessionId))
        sessionModels.set(sessionId, DEFAULT_MODEL);
    }
    return { sessionId };
  }

  function respondPermission({
    requestId,
    allow,
    reason,
  }: {
    requestId: string;
    allow: boolean;
    reason?: string | null;
  }) {
    required(requestId, "requestId");
    const decide = pending.get(requestId);
    if (!decide)
      throw error("Permission request not found.", "PERMISSION_NOT_FOUND");
    decide(allow, reason);
    return true;
  }

  function sendMessage(
    args: SendMessageArgs,
    signal?: AbortSignal,
  ): AsyncIterableIterator<StreamMessage> {
    const controller = new AbortController();
    const stream = (async function* () {
      const { sessionId, prompt } = args;
      required(prompt, "prompt");
      checkSession(sessionId);
      const model = sessionModels.get(sessionId);
      if (!model) throw error("Session not found.", "SESSION_NOT_FOUND");
      busy.add(sessionId);

      // One backpressured channel for SDK output and callbacks that can
      // arrive while the SDK iterator is waiting for a permission decision.
      const channel = new TransformStream<StreamMessage, StreamMessage>();
      const writer = channel.writable.getWriter();
      const reader = channel.readable.getReader();
      const canUseTool: CanUseTool = async (toolName, input, context) => {
        const requestId = crypto.randomUUID();
        const event: PermissionRequest = {
          type: "permission_request",
          requestId,
          sessionId,
          toolName,
          input: JSON.stringify(input),
        };
        const abort = AbortSignal.any([controller.signal, context.signal]);
        return new Promise((resolve) => {
          const deny = () => decide(false);
          function decide(allow: boolean, reason?: string | null) {
            if (!pending.delete(requestId)) return;
            abort.removeEventListener("abort", deny);
            resolve(
              allow
                ? { behavior: "allow", updatedInput: input }
                : { behavior: "deny", message: reason || "Permission denied." },
            );
          }
          pending.set(requestId, decide);
          if (abort.aborted) return deny();
          abort.addEventListener("abort", deny, { once: true });
          writer.write(event).catch(deny);
        });
      };

      async function produce() {
        try {
          for await (const msg of messages(
            prompt,
            {
              model,
              resume: sessionId,
              includePartialMessages: true,
              canUseTool,
            },
            controller,
            signal,
          )) {
            const event = toStreamMessage(msg, sessionId);
            if (!event) continue;
            if (event.type === "result") return event;
            await writer.write(event);
          }
          if (!controller.signal.aborted)
            throw error("The agent returned no result.", "AGENT_NO_RESULT");
        } catch (exc) {
          if (!controller.signal.aborted) await writer.abort(exc);
        } finally {
          await writer.close().catch(() => {});
        }
      }
      const producer = produce();
      let terminal;
      try {
        while (true) {
          const item = await reader.read();
          if (item.done) break;
          yield item.value;
        }
        terminal = await producer;
      } finally {
        controller.abort();
        await reader.cancel().catch(() => {});
        await producer;
        busy.delete(sessionId);
      }
      if (terminal) yield terminal;
    })();
    return {
      [Symbol.asyncIterator]() {
        return this;
      },
      next: () => stream.next(),
      return: () => {
        controller.abort();
        return stream.return(undefined);
      },
    };
  }

  return {
    createSession,
    runPrompt,
    sendMessage,
    resumeSession,
    respondPermission,
  };
}

export const SUPPORTED_MODELS = [
  {
    value: DEFAULT_MODEL,
    displayName: "Claude Sonnet 4.5",
    description: "Most intelligent model",
  },
  {
    value: "claude-opus-4-5-20251101",
    displayName: "Claude Opus 4.5",
    description: "Most capable model",
  },
  {
    value: "claude-3-5-haiku-20241022",
    displayName: "Claude 3.5 Haiku",
    description: "Fastest model",
  },
] as const;
