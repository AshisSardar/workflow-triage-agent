"""Phase 3: labelled dataset integrity, label/SLA consistency, and the loader."""

from collections import Counter
from typing import Any

import psycopg
import pytest

from triage.data.load import DEFAULT_FILE, EVAL_FILE, load_items, read_items
from triage.db import repository as repo
from triage.models.dataset import DatasetItem
from triage.models.taxonomy import CATEGORIES, HARD_TYPES, TEAM_NAMES

Conn = psycopg.Connection[Any]
PRIORITY_RANK = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}


@pytest.fixture(scope="module")
def main_items() -> list[DatasetItem]:
    return read_items(DEFAULT_FILE)


@pytest.fixture(scope="module")
def eval_items() -> list[DatasetItem]:
    return read_items(EVAL_FILE)


@pytest.fixture(scope="module")
def all_items(main_items: list[DatasetItem], eval_items: list[DatasetItem]) -> list[DatasetItem]:
    return main_items + eval_items


# --- shape and split -------------------------------------------------------------------


def test_sizes(main_items: list[DatasetItem], eval_items: list[DatasetItem]) -> None:
    assert (len(main_items), len(eval_items)) == (160, 40)


def test_refs_unique_and_split_disjoint(
    main_items: list[DatasetItem], eval_items: list[DatasetItem]
) -> None:
    main_refs = {i.external_ref for i in main_items}
    eval_refs = {i.external_ref for i in eval_items}
    assert len(main_refs) == len(main_items) and len(eval_refs) == len(eval_items)
    assert not main_refs & eval_refs


def test_no_duplicate_text_across_split(
    main_items: list[DatasetItem], eval_items: list[DatasetItem]
) -> None:
    """Held-out set must not leak: no eval ticket text appears in the main file."""
    main_text = {(i.title, i.body) for i in main_items}
    assert not [i.external_ref for i in eval_items if (i.title, i.body) in main_text]


def test_hard_case_share(main_items: list[DatasetItem], eval_items: list[DatasetItem]) -> None:
    def share(items: list[DatasetItem]) -> float:
        return sum(i.difficulty == "hard" for i in items) / len(items)

    assert 0.15 <= share(main_items) <= 0.25
    assert share(eval_items) >= 0.30


def test_eval_covers_every_label(eval_items: list[DatasetItem]) -> None:
    assert {i.labels.category for i in eval_items} == set(CATEGORIES)
    assert {i.labels.team for i in eval_items} == set(TEAM_NAMES)
    assert {i.labels.priority for i in eval_items} == set(PRIORITY_RANK)
    assert {i.hard_type for i in eval_items if i.hard_type} == set(HARD_TYPES)


def test_overall_balance(all_items: list[DatasetItem]) -> None:
    teams = Counter(i.labels.team for i in all_items)
    assert min(teams.values()) >= 25, teams
    hard = Counter(i.hard_type for i in all_items if i.hard_type)
    assert min(hard.values()) >= 5, hard


def test_review_flags_only_on_hard_items(all_items: list[DatasetItem]) -> None:
    assert all(i.difficulty == "hard" for i in all_items if i.expected_review)
    assert sum(i.expected_review for i in all_items) >= 10


# --- labels vs. deterministic SLA rules (needs the DB function) -------------------------


@pytest.mark.db
def test_labels_respect_sla_floor(conn: Conn, all_items: list[DatasetItem]) -> None:
    """Outside deliberate keyword traps, ground truth is never less urgent than the SLA floor."""
    violations = []
    for item in all_items:
        if item.hard_type == "misleading_keywords":
            continue
        floor = repo.sla_priority(conn, item.labels.category, f"{item.title}\n{item.body}")
        if PRIORITY_RANK[item.labels.priority] > PRIORITY_RANK[floor]:
            violations.append((item.external_ref, item.title, item.labels.priority, floor))
    assert violations == []


@pytest.mark.db
def test_keyword_traps_actually_trip_the_rules(conn: Conn, all_items: list[DatasetItem]) -> None:
    """Enough misleading items have an SLA floor more urgent than the truth to be a real test."""
    tripped = [
        i.external_ref
        for i in all_items
        if i.hard_type == "misleading_keywords"
        and PRIORITY_RANK[repo.sla_priority(conn, i.labels.category, f"{i.title}\n{i.body}")]
        < PRIORITY_RANK[i.labels.priority]
    ]
    assert len(tripped) >= 8, tripped


# --- loader --------------------------------------------------------------------------------


@pytest.mark.db
def test_loader_inserts_then_skips(conn: Conn, main_items: list[DatasetItem]) -> None:
    first = load_items(conn, main_items)
    assert (first.inserted, first.skipped) == (160, 0)
    again = load_items(conn, main_items)
    assert (again.inserted, again.skipped) == (0, 160)


@pytest.mark.db
def test_loader_preserves_fields(conn: Conn, main_items: list[DatasetItem]) -> None:
    load_items(conn, main_items[:1])
    src = main_items[0]
    row = conn.execute(
        "SELECT source, title, body, reporter, created_at, status FROM triage.work_items "
        "WHERE external_ref = %s",
        (src.external_ref,),
    ).fetchone()
    assert row is not None
    assert (row["source"], row["title"], row["body"], row["reporter"]) == (
        src.source, src.title, src.body, src.reporter,
    )  # fmt: skip
    assert row["created_at"] == src.created_at
    assert row["status"] == "new"


def test_read_items_reports_bad_line(tmp_path: Any) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"external_ref": "WI-0001"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.jsonl:1"):
        read_items(bad)
