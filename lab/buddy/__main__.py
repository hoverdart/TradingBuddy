"""Run from the lab directory with uv run --frozen python -m buddy."""

import argparse
import os
from pathlib import Path

from .evidence import catalog
from .journal import HOME, db, initialize, put, rows, settings
from .research import run


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument(
        "command", choices=["sync", "serve", "cycle", "daily", "pause", "resume", "status", "ask"]
    )
    cli.add_argument("--question")
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--home", type=Path, default=HOME)
    args = cli.parse_args()
    home = args.home.absolute()
    initialize(home)
    with db(home) as c:
        match args.command:
            case "sync":
                print(catalog(c))
            case "serve":
                import uvicorn

                from .api import create

                web = Path(__file__).resolve().parents[1] / "web/dist"
                uvicorn.run(
                    create(home, web),
                    host="127.0.0.1",
                    port=args.port,
                    access_log=False,
                    proxy_headers=False,
                )
            case "pause" | "resume":
                policy = settings(c)
                policy["paused"] = args.command == "pause"
                put(c, "settings", "policy", "Research settings", policy=policy)
                print(policy)
            case "status":
                print(settings(c), rows(c, ["job"])[:1])
            case _:
                if args.command == "ask" and not args.question:
                    cli.error("--question required")
                if args.command == "daily" and settings(c)["paused"]:
                    return
                print(run(home, args.question, args.command == "daily"))


if __name__ == "__main__":
    main()
