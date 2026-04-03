"""Исключения очереди (маппятся в application-слой)."""


class UserPendingLimitExceeded(Exception):
    """У пользователя слишком много незавершённых задач в очереди."""
