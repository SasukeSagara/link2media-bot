"""Queue exceptions (mapped to application layer)."""


class UserPendingLimitExceeded(Exception):
    """User has too many pending tasks in queue."""
