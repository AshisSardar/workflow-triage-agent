"""Load labelled work items from JSONL into triage.work_items (labels are not stored).

Idempotent: items whose external_ref already exists are skipped. One transaction per run.

    python -m uv run python -m triage.data.load [--file data/work_items.jsonl] [--dry-run]
"""

import argparse
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from triage.db import repository as repo
from triage.db.connection import connect
from triage.db.repository import Conn
from triage.models.dataset import DatasetItem
from triage.models.records import NewWorkItem

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
DEFAULT_FILE = DATA_DIR / "work_items.jsonl"
EVAL_FILE = DATA_DIR / "eval_set.jsonl"


@dataclass(frozen=True)
class LoadResult:
    inserted: int
    skipped: int


def read_items(path: Path) -> list[DatasetItem]:
    """Parse and validate every line; raises with the line number on the first bad one."""
    items: list[DatasetItem] = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            items.append(DatasetItem.model_validate_json(line))
        except ValueError as e:
            raise ValueError(f"{path.name}:{n}: {e}") from e
    return items


def to_work_item(item: DatasetItem) -> NewWorkItem:
    return NewWorkItem(
        source=item.source,
        title=item.title,
        body=item.body,
        reporter=item.reporter,
        external_ref=item.external_ref,
        created_at=item.created_at,
    )


def load_items(conn: Conn, items: Iterable[DatasetItem]) -> LoadResult:
    """Insert items that are not in the DB yet. Does not commit."""
    inserted = skipped = 0
    for item in items:
        if repo.insert_work_item_if_new(conn, to_work_item(item)) is None:
            skipped += 1
        else:
            inserted += 1
    return LoadResult(inserted=inserted, skipped=skipped)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Load labelled work items into the DB.")
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    parser.add_argument("--database-url", help="defaults to DATABASE_URL from .env")
    parser.add_argument("--dry-run", action="store_true", help="validate the file only")
    args = parser.parse_args(argv)

    items = read_items(args.file)
    print(f"{args.file.name}: {len(items)} valid items")
    if args.dry_run:
        return
    with connect(args.database_url) as conn, conn.transaction():
        result = load_items(conn, items)
    print(f"inserted {result.inserted}, skipped {result.skipped} (already loaded)")


if __name__ == "__main__":
    main()
