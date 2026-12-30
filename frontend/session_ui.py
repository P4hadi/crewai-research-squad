"""Session-local presentation state for the research workspace."""

PHASE_LABELS = {
    "pending": "Queued for research",
    "researching": "Planning and researching sources",
    "awaiting_approval": "Research ready - awaiting source approval",
    "writing": "Writing and verifying the report",
    "completed": "Report completed",
    "failed": "Investigation failed",
}


def reset_execution(state, session_id):
    state["execution_session_id"] = session_id
    state["execution_events"] = []


def record_phase(state, session_id, status):
    if state.get("execution_session_id") != session_id:
        reset_execution(state, session_id)
    events = state.setdefault("execution_events", [])
    label = PHASE_LABELS.get(status, "Updating investigation")
    if not events or events[-1] != label:
        events.append(label)
    return label


def verification_label(review):
    status = review.get("review_status", "review_unavailable")
    label = {"completed": "Review completed", "needs_review": "Needs review"}.get(
        status, "Review unavailable")
    score = review.get("score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        label += f" ({score:g}/10)"
    return f"Semantic Claim Verification - {label}"
