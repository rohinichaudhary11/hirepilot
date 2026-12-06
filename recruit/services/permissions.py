"""Single source of truth for who may change what.

Used by the normal CRUD views AND by the AI agent's confirm step, so the chatbot
can never do more than the logged-in user could do by hand.
"""
from decimal import Decimal, InvalidOperation

from ..models import Candidate, Role, Stage

# Fields the agent may ever propose to change (whitelist). Everything else is refused.
AGENT_FIELDS = {"stage", "notes", "notice_period_days"}

ROLE_FIELDS = {
    Role.MANAGER: {"stage", "notes", "notice_period_days"},
    Role.RECRUITER: {"stage", "notes"},
    Role.VIEWER: set(),
}
# Stages a recruiter may NOT move someone into (managers own the final decisions).
MANAGER_ONLY_STAGES = {Stage.OFFER, Stage.HIRED}


def role_of(user) -> str:
    profile = getattr(user, "profile", None)
    return profile.role if profile else Role.VIEWER


def can_write(user) -> bool:
    return role_of(user) in (Role.MANAGER, Role.RECRUITER)


def can_delete(user) -> bool:
    return role_of(user) == Role.MANAGER


def check_change(user, candidate: Candidate, field: str, raw_value):
    """Validate a proposed change. Returns (normalized_value, error). error is None when allowed."""
    if field not in AGENT_FIELDS:
        return None, f"'{field}' is not a field the assistant may change."
    if field not in ROLE_FIELDS.get(role_of(user), set()):
        return None, f"Your role ({role_of(user)}) is not allowed to change '{field}'."

    if field == "stage":
        value = str(raw_value).strip().lower()
        if value not in Stage.values:
            return None, f"Unknown stage '{raw_value}'. Valid stages: {', '.join(Stage.values)}."
        if value in MANAGER_ONLY_STAGES and role_of(user) != Role.MANAGER:
            return None, f"Only a hiring manager can move a candidate to '{value}'."
        if candidate.stage in (Stage.HIRED, Stage.REJECTED) and role_of(user) != Role.MANAGER:
            return None, f"Candidate is already {candidate.stage}; only a manager can reopen them."
        if value == candidate.stage:
            return None, f"Candidate is already in '{value}'."
        return value, None

    if field == "notice_period_days":
        try:
            days = int(Decimal(str(raw_value).strip()))
        except (InvalidOperation, ValueError):
            return None, "Notice period must be a whole number of days."
        if not 0 <= days <= 365:
            return None, "Notice period must be between 0 and 365 days."
        return days, None

    if field == "notes":
        text = str(raw_value).strip()
        if not text:
            return None, "Note text is empty."
        return text[:2000], None

    return None, "Unsupported field."


def current_value(candidate: Candidate, field: str) -> str:
    v = getattr(candidate, field)
    return "" if v is None else str(v)
