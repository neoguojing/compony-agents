"""Protocol servers start as one process per business server module."""

from compony_agents.protocol_server.servers import SERVERS


def main() -> None:
    entrypoints = "\n  ".join(
        f"python -m {spec.split(':', 1)[0]}" for spec in sorted(SERVERS.values())
    )
    raise SystemExit(
        "There is no shared protocol server entry point; start one business server process:\n"
        f"  {entrypoints or '(no business servers registered)'}"
    )


if __name__ == "__main__":
    main()
