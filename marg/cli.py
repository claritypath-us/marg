"""Command-line interface for marg.

Provides the `marg` command with subcommands for running the proxy server.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> None:
    """Main CLI entry point.

    Args:
        argv: Arguments without the program name; defaults to ``sys.argv``.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="marg",
        description="OpenAI-compatible LLM routing proxy",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # serve command
    serve_parser = subparsers.add_parser("serve", help="Start the proxy server")
    serve_parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind to (default: 127.0.0.1)",
    )
    serve_parser.add_argument(
        "--port",
        type=int,
        default=8010,
        help="Port to listen on (default: 8010)",
    )
    serve_parser.add_argument(
        "--config",
        help="Path to marg.toml configuration file",
    )
    serve_parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reload on code changes (dev mode)",
    )

    # init-worker command
    init_parser = subparsers.add_parser(
        "init-worker", help="Scaffold your own marg Worker for Cloudflare"
    )
    init_parser.add_argument("directory", help="Directory to create (must be empty or absent)")
    init_parser.add_argument("--name", default="marg", help="Cloudflare Worker name")

    args = parser.parse_args(argv)

    if args.command == "serve":
        serve(
            host=args.host,
            port=args.port,
            config=args.config,
            reload=args.reload,
        )
    elif args.command == "init-worker":
        init_worker(args.directory, args.name)
    else:
        parser.print_help()
        sys.exit(1)


def init_worker(directory: str, name: str) -> None:
    """Scaffold an independent marg Worker project and print what was written.

    Args:
        directory: Directory to create.
        name: Cloudflare Worker name.
    """
    from .scaffold import scaffold_worker

    try:
        written = scaffold_worker(Path(directory), name)
    except (ValueError, FileExistsError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    for path in written:
        print(path)
    print(f"Next: follow {Path(directory) / 'DEPLOY.md'}")


def serve(
    host: str = "127.0.0.1",
    port: int = 8010,
    config: str | None = None,
    reload: bool = False,
) -> None:
    """Start the marg proxy server.

    Args:
        host: Host to bind to.
        port: Port to listen on.
        config: Path to marg.toml configuration file.
        reload: Enable auto-reload on code changes.
    """
    import os

    import uvicorn

    # Set config path if provided
    if config:
        os.environ["MARG_CONFIG"] = config

    # Build app from config
    from ._version import __version__
    from .proxy import Proxy

    try:
        proxy = Proxy.from_env()
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        print(
            "\nUsage:\n"
            "  1. Create marg.toml from marg.toml.example\n"
            "  2. Set VAULT_URL and VAULT_TOKEN in ~/docker/stack/.env\n"
            "  3. Run: marg serve --config marg.toml\n"
            "\nOr set MARG_BACKENDS as JSON:\n"
            '  export MARG_BACKENDS=\'{"openai": {"base_url": "...", ...}}\'\n'
            "  marg serve",
            file=sys.stderr,
        )
        sys.exit(1)

    app = proxy.build_app()

    print(f"Starting marg v{__version__}")
    print(f"  Listening on http://{host}:{port}")
    print(f"  Backends: {', '.join(proxy.router.backends.keys())}")
    if proxy.contexts.names:
        print(
            f"  Contexts: {', '.join(proxy.contexts.names)} "
            f"(default: {proxy.default_context}, auth: "
            f"{'required' if proxy.contexts.required else 'off'})"
        )
    print(f"  Docs: http://{host}:{port}/docs")
    print("\nEndpoints:")
    print(f"  POST http://{host}:{port}/v1/chat/completions  (OpenAI)")
    print(f"  POST http://{host}:{port}/v1/messages          (Anthropic)")
    print(f"  POST http://{host}:{port}/v1/messages/count_tokens")
    print(f"  POST http://{host}:{port}/v1/embeddings")
    print(f"  GET  http://{host}:{port}/v1/models")
    print(f"  GET  http://{host}:{port}/health")
    print(f"  GET  http://{host}:{port}/stats")
    print("\nPress Ctrl+C to stop\n")

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
        reload=reload,
    )


if __name__ == "__main__":
    main()
