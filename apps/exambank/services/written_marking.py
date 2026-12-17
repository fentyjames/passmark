"""AI marking of written sittings (full exams, spec §8).

Placeholder: Task 8 of the full-exam plan fills in mark_session (AI pass per
selected text answer, clamped marks, retry once, photo-only answers skipped).
submit of a written sitting already queues tasks.mark_written_session_task.
"""


def mark_session(session_id, client=None) -> dict:
    """Mark the pending written answers of one sitting. Task 8 fills this in;
    until then nothing is marked."""
    return {'done': 0, 'skipped': 0, 'failed': 0}
