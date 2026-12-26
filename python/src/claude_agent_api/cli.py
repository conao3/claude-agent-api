import asyncio
from contextlib import aclosing

from .client import DEFAULT_MODEL, AgentOperationError, ClaudeAgentClient
from .config import get_claude_cli_path
from .models import AssistantMessage, PermissionRequest, ResultMessage


async def run_prompt_command(
    client: ClaudeAgentClient, prompt: str, model: str | None = None
):
    result = await client.run_prompt(prompt, model)
    print(f"Result: {result.result}")
    print(f"Session ID: {result.session_id}")
    print(f"Cost: ${result.total_cost_usd:.6f}")
    print(f"Duration: {result.duration_ms:.0f}ms")


async def interactive_mode(client: ClaudeAgentClient, model: str | None = None):
    print("Creating new session...")
    session = await client.create_session(model)
    print(f"Session created: {session.session_id}")
    print("Enter your prompts (type 'exit' to quit):\n")

    while True:
        try:
            prompt = input("> ")
            if prompt.lower() in ["exit", "quit"]:
                break
            if not prompt.strip():
                continue

            async with aclosing(
                client.send_message(session.session_id, prompt)
            ) as messages:
                async for message in messages:
                    if isinstance(message, AssistantMessage):
                        if message.message:
                            print(message.message)
                    elif isinstance(message, PermissionRequest):
                        answer = input(
                            f"Allow {message.tool_name} {message.input}? [y/N] "
                        )
                        client.respond_permission(
                            message.request_id, answer.lower() == "y"
                        )
                    elif isinstance(message, ResultMessage):
                        if message.is_error or message.subtype != "success":
                            print("\nError: The agent request failed.")
                        elif message.result:
                            print(f"\nResult: {message.result}")
                        print(
                            f"Cost: ${message.total_cost_usd:.6f}, Duration: {message.duration_ms:.0f}ms\n"
                        )
        except (KeyboardInterrupt, EOFError):
            print("\nExiting...")
            break
        except (AgentOperationError, ValueError) as e:
            print(f"Error: {e}")


async def main_async():
    import argparse

    parser = argparse.ArgumentParser(description="Claude Agent API Client")
    parser.add_argument("--model", help="Claude model to use")
    parser.add_argument("--cli-path", help="Path to Claude Code CLI")
    parser.add_argument(
        "--timeout", type=float, help="Per-turn agent timeout in seconds"
    )

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    prompt_parser = subparsers.add_parser("prompt", help="Run a single prompt")
    prompt_parser.add_argument("prompt", help="Prompt to send")

    message_parser = subparsers.add_parser(
        "message", help="Session scope and interactive messaging"
    )
    message_parser.add_argument("session_id", help="Session ID")
    message_parser.add_argument("prompt", help="Prompt to send")

    subparsers.add_parser("interactive", help="Start interactive mode")

    args = parser.parse_args()

    if args.command == "message":
        parser.error(
            "Sessions belong to the client that created them and cannot be resumed "
            "across CLI invocations. Use 'claude-agent-api interactive' for multiple turns."
        )

    cli_path = args.cli_path or get_claude_cli_path()
    try:
        client = ClaudeAgentClient(
            model=args.model or DEFAULT_MODEL, cli_path=cli_path, timeout=args.timeout
        )
    except ValueError as exc:
        parser.error(str(exc))

    try:
        if args.command == "prompt":
            await run_prompt_command(client, args.prompt, args.model)
        elif args.command == "interactive":
            await interactive_mode(client, args.model)
        else:
            parser.print_help()
    except AgentOperationError as exc:
        parser.exit(1, f"{exc.code}: {exc}\n")
    finally:
        await client.close()


def main():
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
