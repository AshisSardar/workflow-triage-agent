"""Label vocabulary shared by the dataset, the agent's structured outputs, and evaluation."""

from typing import Literal, get_args

Priority = Literal["P1", "P2", "P3", "P4"]

Category = Literal[
    "incident",  # something that worked is now broken
    "performance",  # works, but slow or degraded
    "service_request",  # standard ask: provision, configure, export
    "access_request",  # grant, change or revoke access
    "account_issue",  # locked out, password expired, MFA
    "change_request",  # planned change needing approval/scheduling
    "billing_inquiry",  # invoices, charges, refunds
    "security",  # suspected compromise, phishing, policy violation
    "question",  # how-to / information only
]

TeamName = Literal["Database", "Network", "Application Support", "Access/IAM", "Billing", "Infra"]

HardType = Literal["vague", "multi_issue", "misleading_keywords", "non_english", "very_short"]

CATEGORIES: tuple[str, ...] = get_args(Category)
TEAM_NAMES: tuple[str, ...] = get_args(TeamName)
HARD_TYPES: tuple[str, ...] = get_args(HardType)
