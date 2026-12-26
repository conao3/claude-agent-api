import SchemaBuilder from "@pothos/core";
import {
  createAgent,
  SUPPORTED_MODELS,
  type PermissionRequest,
  type SystemEvent,
} from "./agent";
import type {
  SDKAssistantMessage,
  SDKUserMessage,
  SDKUserMessageReplay,
  SDKResultMessage,
  SDKPartialAssistantMessage,
  SDKCompactBoundaryMessage,
} from "@anthropic-ai/claude-agent-sdk";

export function createSchema(agent = createAgent()) {
  const builder = new SchemaBuilder<{
    DefaultFieldNullability: false;
    Context: { request?: { signal: AbortSignal } };
  }>({ defaultFieldNullability: false });

  const SessionResultType = builder.objectRef<{
    sessionId: string;
  }>("SessionResult");

  SessionResultType.implement({
    fields: (t) => ({
      sessionId: t.exposeString("sessionId"),
    }),
  });

  const PromptResultType = builder.objectRef<{
    result: string;
    sessionId: string;
    totalCostUsd: number;
    durationMs: number;
  }>("PromptResult");

  PromptResultType.implement({
    fields: (t) => ({
      result: t.exposeString("result"),
      sessionId: t.exposeString("sessionId"),
      totalCostUsd: t.exposeFloat("totalCostUsd"),
      durationMs: t.exposeFloat("durationMs"),
    }),
  });

  const ModelInfoType = builder.objectRef<{
    value: string;
    displayName: string;
    description: string;
  }>("ModelInfo");

  ModelInfoType.implement({
    fields: (t) => ({
      value: t.exposeString("value"),
      displayName: t.exposeString("displayName"),
      description: t.exposeString("description"),
    }),
  });

  type AssistantMessageWithStringContent = Omit<
    SDKAssistantMessage,
    "message"
  > & {
    message: string;
  };

  const AssistantMessageType =
    builder.objectRef<AssistantMessageWithStringContent>("AssistantMessage");

  AssistantMessageType.implement({
    fields: (t) => ({
      type: t.expose("type", { type: "String" }),
      uuid: t.expose("uuid", { type: "String" }),
      sessionId: t.expose("session_id", { type: "String" }),
      parentToolUseId: t.expose("parent_tool_use_id", {
        type: "String",
        nullable: true,
      }),
      message: t.expose("message", { type: "String" }),
    }),
  });

  const UserMessageType = builder.objectRef<
    SDKUserMessage & { session_id: string }
  >("UserMessage");

  UserMessageType.implement({
    fields: (t) => ({
      type: t.expose("type", { type: "String" }),
      uuid: t.expose("uuid", { type: "String", nullable: true }),
      sessionId: t.expose("session_id", { type: "String" }),
      parentToolUseId: t.expose("parent_tool_use_id", {
        type: "String",
        nullable: true,
      }),
    }),
  });

  const UserMessageReplayType =
    builder.objectRef<SDKUserMessageReplay>("UserMessageReplay");

  UserMessageReplayType.implement({
    fields: (t) => ({
      type: t.expose("type", { type: "String" }),
      uuid: t.expose("uuid", { type: "String" }),
      sessionId: t.expose("session_id", { type: "String" }),
      parentToolUseId: t.expose("parent_tool_use_id", {
        type: "String",
        nullable: true,
      }),
    }),
  });

  const ResultMessageType =
    builder.objectRef<SDKResultMessage>("ResultMessage");

  ResultMessageType.implement({
    fields: (t) => ({
      type: t.expose("type", { type: "String" }),
      subtype: t.expose("subtype", { type: "String" }),
      uuid: t.expose("uuid", { type: "String" }),
      sessionId: t.expose("session_id", { type: "String" }),
      durationMs: t.expose("duration_ms", { type: "Float" }),
      durationApiMs: t.expose("duration_api_ms", { type: "Float" }),
      isError: t.expose("is_error", { type: "Boolean" }),
      numTurns: t.expose("num_turns", { type: "Int" }),
      totalCostUsd: t.expose("total_cost_usd", { type: "Float" }),
      result: t.field({
        type: "String",
        nullable: true,
        resolve: (msg) =>
          msg.subtype === "success" && !msg.is_error ? msg.result : null,
      }),
    }),
  });

  const SystemMessageType = builder.objectRef<SystemEvent>("SystemMessage");

  SystemMessageType.implement({
    fields: (t) => ({
      type: t.expose("type", { type: "String" }),
      subtype: t.expose("subtype", { type: "String" }),
      uuid: t.expose("uuid", { type: "String" }),
      sessionId: t.expose("session_id", { type: "String" }),
    }),
  });

  const PartialAssistantMessageType =
    builder.objectRef<SDKPartialAssistantMessage>("PartialAssistantMessage");

  PartialAssistantMessageType.implement({
    fields: (t) => ({
      type: t.expose("type", { type: "String" }),
      uuid: t.expose("uuid", { type: "String" }),
      sessionId: t.expose("session_id", { type: "String" }),
      parentToolUseId: t.expose("parent_tool_use_id", {
        type: "String",
        nullable: true,
      }),
    }),
  });

  const CompactBoundaryMessageType =
    builder.objectRef<SDKCompactBoundaryMessage>("CompactBoundaryMessage");

  CompactBoundaryMessageType.implement({
    fields: (t) => ({
      type: t.expose("type", { type: "String" }),
      subtype: t.expose("subtype", { type: "String" }),
      uuid: t.expose("uuid", { type: "String" }),
      sessionId: t.expose("session_id", { type: "String" }),
    }),
  });

  const PermissionRequestType = builder
    .objectRef<PermissionRequest>("PermissionRequest")
    .implement({
      fields: (t) => ({
        type: t.exposeString("type"),
        sessionId: t.exposeString("sessionId"),
        requestId: t.exposeString("requestId"),
        toolName: t.exposeString("toolName"),
        input: t.exposeString("input"),
      }),
    });

  const MessageUnion = builder.unionType("Message", {
    types: [
      PermissionRequestType,
      AssistantMessageType,
      UserMessageType,
      UserMessageReplayType,
      ResultMessageType,
      SystemMessageType,
      PartialAssistantMessageType,
      CompactBoundaryMessageType,
    ],
    resolveType: (msg) => {
      if (msg.type === "permission_request") return "PermissionRequest";
      if (msg.type === "assistant") return "AssistantMessage";
      if (msg.type === "user") {
        if ("isReplay" in msg && msg.isReplay) return "UserMessageReplay";
        return "UserMessage";
      }
      if (msg.type === "result") return "ResultMessage";
      if (msg.type === "system") {
        if (msg.subtype === "compact_boundary") return "CompactBoundaryMessage";
        return "SystemMessage";
      }
      if (msg.type === "stream_event") return "PartialAssistantMessage";
      return null;
    },
  });

  function helloResolver(name: string | null | undefined): string {
    return `hello ${name || "world"}`;
  }

  builder.queryType({
    fields: (t) => ({
      hello: t.string({
        args: {
          name: t.arg.string(),
        },
        resolve: (parent, { name }) => helloResolver(name),
      }),
      supportedModels: t.field({
        type: [ModelInfoType],
        resolve: () => SUPPORTED_MODELS,
      }),
    }),
  });

  builder.mutationType({
    fields: (t) => ({
      resumeSession: t.field({
        type: SessionResultType,
        args: { sessionId: t.arg.string({ required: true }) },
        resolve: (_, args) => agent.resumeSession(args.sessionId),
      }),
      respondPermission: t.boolean({
        args: {
          requestId: t.arg.string({ required: true }),
          allow: t.arg.boolean({ required: true }),
          reason: t.arg.string(),
        },
        resolve: (_, args) => agent.respondPermission(args),
      }),
      createSession: t.field({
        type: SessionResultType,
        args: {
          model: t.arg.string(),
        },
        resolve: (_parent, args, context) =>
          agent.createSession(args, context?.request?.signal),
      }),
      runPrompt: t.field({
        type: PromptResultType,
        args: {
          prompt: t.arg.string({ required: true }),
          model: t.arg.string(),
        },
        resolve: (_parent, args, context) =>
          agent.runPrompt(args, context?.request?.signal),
      }),
    }),
  });

  builder.subscriptionType({
    fields: (t) => ({
      sendMessage: t.field({
        type: MessageUnion,
        args: {
          sessionId: t.arg.string({ required: true }),
          prompt: t.arg.string({ required: true }),
        },
        subscribe: (_parent, args, context) =>
          agent.sendMessage(args, context?.request?.signal),
        resolve: (message) => message,
      }),
    }),
  });

  return builder.toSchema();
}

export const schema = createSchema();
