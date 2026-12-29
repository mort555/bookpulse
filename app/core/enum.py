from enum import StrEnum, auto


class Roles(StrEnum):
    """User roles."""

    ADMIN = auto()
    MANAGER = auto()
    VIEWER = auto()


class AuditAction(StrEnum):
    AUTH_SIGNUP = "auth_signup"
    AUTH_LOGIN_SUCCESS = "auth_login_success"
    AUTH_LOGIN_FAILURE = "auth_login_failure"
    AUTH_REFRESH_SUCCESS = "auth_refresh_success"
    AUTH_LOGOUT = "auth_logout"
    PASSWORD_RESET_REQUESTED = "password_reset_requested"
    PASSWORD_RESET = "password_reset"
    USER_CREATE = "user_create"
    USER_UPDATE = "user_update"
    USER_ROLE_CHANGED = "user_role_changed"
    USER_DEACTIVATE = "user_deactivate"


class TokenScope(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"
    FORGOT_PASSWORD = "forgot_password"

