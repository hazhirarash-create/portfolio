import argparse
from contextlib import closing
from core.environment import load_project_env


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Process one batch of pending image deletions.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Maximum number of jobs to process (default: 100).",
    )
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be positive")

    load_project_env()

    from core.logging_config import setup_logging
    from database import SessionLocal
    from services.image_service import process_pending_image_deletions
    from storage.s3 import create_s3_client

    setup_logging()

    with closing(create_s3_client()) as client:
        completed, failed = process_pending_image_deletions(
            session_factory=SessionLocal,
            client=client,
            limit=args.limit,
        )

    print(f"Image cleanup: completed={completed}, failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
