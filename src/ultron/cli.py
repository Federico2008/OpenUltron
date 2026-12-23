"""``ultron serve``: Ultron's server, by hand. The desktop app starts it by itself."""

from __future__ import annotations

import argparse
import logging

HOST = "127.0.0.1"  # only this PC, always


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ultron", description="Ultron's server")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="start Ultron's server on this PC")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    import uvicorn

    from ultron import keys

    keys.load()  # before the server is imported: some modules read their settings then
    from ultron.server.app import create_app, start_helpers

    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = create_app()
    start_helpers()
    # The HUD asks for something every few seconds: a line for each is only noise.
    uvicorn.run(
        app,
        host=HOST,
        port=args.port,
        log_level="info",
        access_log=False,
        timeout_graceful_shutdown=1,  # the window always has a request waiting
    )


if __name__ == "__main__":
    main()
