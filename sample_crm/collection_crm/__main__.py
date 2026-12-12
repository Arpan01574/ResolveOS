import argparse
import asyncio


def main() -> None:
    parser = argparse.ArgumentParser(prog="collectcrm")
    commands = parser.add_subparsers(required=True, dest="action")
    commands.add_parser("migrate")
    run = commands.add_parser("serve")
    run.add_argument("--container", action="store_true")
    data = commands.add_parser("seed")
    for name in ("seed", "agents", "customers", "payments", "calls", "activities"):
        data.add_argument("--" + name, type=int)
    args = parser.parse_args()
    if args.action == "migrate":
        from .admin import migrate

        migrate()
    elif args.action == "seed":
        from .config import Owner
        from .seed import Counts, seed

        asyncio.run(
            seed(
                Owner(),
                Counts.model_validate(
                    {k: v for k, v in vars(args).items() if k != "action" and v is not None}
                ),
            )
        )
    else:
        import uvicorn

        uvicorn.run(
            "sample_crm.collection_crm.main:create_app",
            factory=True,
            host="0.0.0.0" if args.container else "127.0.0.1",
            port=8100,
            access_log=False,
        )


if __name__ == "__main__":
    main()
