import {
  query,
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
export type StreamMessage =
  | (Omit<SDKAssistantMessage, "message"> & { message: string })
  | SDKUserMessage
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

export function createAgent(openQuery: OpenQuery = query) {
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
      if (msg.type === "result") result = msg;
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
      if (msg.type === "result") result = msg;
    }
    const complete = successful(result);
    return {
      result: complete.result,
      sessionId: complete.session_id,
      totalCostUsd: complete.total_cost_usd,
      durationMs: complete.duration_ms,
    };
  }

  function sendMessage(
    args: SendMessageArgs,
    signal?: AbortSignal,
  ): AsyncIterableIterator<StreamMessage> {
    required(args.prompt, "prompt");
    required(args.sessionId, "sessionId");
    const controller = new AbortController();
    const stream = (async function* () {
      let complete = false;
      for await (const msg of messages(
        args.prompt,
        {
          model: sessionModels.get(args.sessionId) ?? DEFAULT_MODEL,
          resume: args.sessionId,
          includePartialMessages: true,
        },
        controller,
        signal,
      )) {
        const event = toStreamMessage(msg, args.sessionId);
        if (!event) continue;
        if (event.type === "result") complete = true;
        yield event;
      }
      if (!complete && !controller.signal.aborted) {
        throw error("The agent returned no result.", "AGENT_NO_RESULT");
      }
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

  return { createSession, runPrompt, sendMessage };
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
