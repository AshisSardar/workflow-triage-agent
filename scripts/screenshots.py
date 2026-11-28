"""Capture the README screenshots by driving the real reviewer UI.

    python -m uv run streamlit run app/streamlit_app.py --server.port 8599     # terminal 1
    python -m uv run --group docs python scripts/screenshots.py --url http://localhost:8599

Uses an installed Microsoft Edge (or Chrome with --channel chrome); no browser download.
Makes real LLM calls for two tickets and writes them to the DATABASE_URL database, like a
user would. Output: docs/screenshots/*.png
"""

import argparse
import re
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"
WIDTH = 1440
LLM_TIMEOUT_MS = 180_000

AUTO_TICKET = {
    "Title": "How do I download past invoices as CSV?",
    "Description": (
        "Our finance team needs the last 12 months of invoices as a CSV export for the "
        "annual audit. Where in the billing portal can we do that? No rush."
    ),
    "Reporter": "lena.k@corp.example",
}
REVIEW_TICKET = {
    "Title": "Checkout down for all customers",
    "Description": (
        "Production checkout returns HTTP 500 for every customer since 09:40. "
        "Orders are failing across all regions."
    ),
    "Reporter": "oncall@corp.example",
}


def shoot(page: Page, name: str) -> None:
    """Grow the viewport to the app's content height, then capture it."""
    page.wait_for_timeout(800)  # let Streamlit finish its last paint
    height = page.evaluate(
        """() => {
            const el = document.querySelector('[data-testid="stMain"]')
                || document.querySelector('[data-testid="stAppViewContainer"]');
            return Math.max(el ? el.scrollHeight : 0, document.body.scrollHeight);
        }"""
    )
    page.set_viewport_size({"width": WIDTH, "height": min(max(int(height) + 40, 800), 4000)})
    page.wait_for_timeout(500)
    path = OUT / f"{name}.png"
    page.screenshot(path=str(path))
    print(f"saved {path.relative_to(ROOT)}")


def submit(page: Page, url: str, ticket: dict[str, str]) -> tuple[int, bool]:
    """Submit one ticket on the Submit page; return (work item id, paused for review)."""
    page.goto(url)
    page.get_by_text("Submit a work item").first.wait_for()
    for label, value in ticket.items():
        page.get_by_label(label, exact=True).fill(value)
    page.get_by_role("button", name="Run triage").click()
    done = page.get_by_text(re.compile(r"^Assigned to |^Sent to the review queue"))
    done.first.wait_for(timeout=LLM_TIMEOUT_MS)
    caption = page.get_by_text(re.compile(r"Work item id \d+")).first.inner_text()
    item_id = int(re.search(r"Work item id (\d+)", caption).group(1))  # type: ignore[union-attr]
    paused = page.get_by_text("Sent to the review queue").count() > 0
    # The status box collapses when the run settles; reopen it to show every node's card.
    page.get_by_text(re.compile(rf"^Item {item_id}: ")).first.click()
    page.get_by_text("Confidence gate").first.wait_for()
    return item_id, paused


def shoot_audit(page: Page, url: str, item_id: int) -> None:
    page.set_viewport_size({"width": WIDTH, "height": 1000})
    page.goto(f"{url}/audit?item={item_id}")
    page.get_by_text("Human review").first.wait_for(timeout=30_000)
    shoot(page, "04_audit")


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture README screenshots.")
    parser.add_argument("--url", default="http://localhost:8599")
    parser.add_argument("--channel", default="msedge", help="msedge | chrome")
    parser.add_argument("--audit-item", type=int, help="only re-shoot the Audit page for this id")
    args = parser.parse_args()
    url = args.url.rstrip("/")
    OUT.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel, headless=True)
        page = browser.new_page(viewport={"width": WIDTH, "height": 1000})
        if args.audit_item:
            shoot_audit(page, url, args.audit_item)
            return

        auto_id, auto_paused = submit(page, url, AUTO_TICKET)
        shoot(page, "01_submit_review" if auto_paused else "01_submit_auto")
        review_id, _ = submit(page, url, REVIEW_TICKET)
        shoot(page, "02_submit_paused")

        page.set_viewport_size({"width": WIDTH, "height": 1000})
        page.goto(f"{url}/review_queue")
        reviewer = page.get_by_label("Reviewer", exact=True)
        reviewer.fill("demo-reviewer")
        reviewer.press("Enter")
        page.get_by_role("button", name="Approve").first.wait_for()
        shoot(page, "03_review_queue")

        card = page.locator(f"[class*='st-key-card-wi-{review_id}-']").first
        card.get_by_role("button", name="Approve").click()
        page.get_by_text(f"Item {review_id}: approve by").first.wait_for(timeout=LLM_TIMEOUT_MS)

        shoot_audit(page, url, review_id)
        browser.close()
    print(f"items: auto={auto_id} (paused={auto_paused}), reviewed={review_id}")


if __name__ == "__main__":
    main()
