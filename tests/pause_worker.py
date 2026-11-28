"""Run in a separate process by test_human_review: create an item, run it until it pauses
for human review, print the ids as JSON, and exit. The test then resumes it from a fresh
process state, proving the pause survived a restart.

    python -m tests.pause_worker
"""

import json

from tests.fakes import FakeStructuredLLM
from triage.config import get_settings
from triage.db import repository as repo
from triage.db.checkpointer import open_checkpointer
from triage.db.connection import connect
from triage.models.outputs import ClassifyOutput, RouteOutput
from triage.models.records import NewWorkItem
from triage.run import run_item

LOW_CONFIDENCE = FakeStructuredLLM(
    {
        ClassifyOutput: [
            ClassifyOutput(category="performance", confidence=0.55, reasoning="Maybe slow."),
            ClassifyOutput(category="incident", confidence=0.6, reasoning="Maybe broken."),
        ],
        RouteOutput: RouteOutput(team="Application Support", confidence=0.5, reasoning="Unsure."),
    }
)


def main() -> None:
    url = get_settings().test_database_url
    assert url is not None
    with connect(url.get_secret_value(), autocommit=True) as conn:
        item = repo.create_work_item(
            conn,
            NewWorkItem(
                source="chat",
                title="VPN slow and dropping",
                body="vpn keeps dropping since the morning, everyone on 2nd floor",
                reporter="worker@corp.example",
            ),
        )
        with open_checkpointer(url.get_secret_value()) as checkpointer:
            outcome = run_item(
                conn,
                item.id,
                llm=LOW_CONFIDENCE,
                model_name="fake-model",
                prompt_version="v1",
                checkpointer=checkpointer,
            )
    print(
        json.dumps(
            {
                "work_item_id": item.id,
                "thread_id": outcome.run.thread_id,
                "run_id": str(outcome.run.run_id),
                "paused": outcome.paused,
                "run_status": outcome.run.status,
            }
        )
    )


if __name__ == "__main__":
    main()
