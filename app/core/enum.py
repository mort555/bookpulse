from enum import StrEnum, auto


class Roles(StrEnum):
    """User roles."""

    ADMIN = auto()
    MANAGER = auto()
    VIEWER = auto()


class TokenScope(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"
    EMAIL = "email"
