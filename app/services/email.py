from pathlib import Path

from app.core.config import get_settings
from fastapi_mail import ConnectionConfig, FastMail, MessageSchema, MessageType
from pydantic import EmailStr, NameEmail


class EmailConfigurationError(RuntimeError):
    pass


def _connection_config() -> ConnectionConfig:
    settings = get_settings()
    if not settings.mail_server or not settings.mail_from:
        raise EmailConfigurationError(
            "MAIL_SERVER and MAIL_FROM must be configured to send email"
        )
    if settings.mail_use_credentials and (
        not settings.mail_username or not settings.mail_password.get_secret_value()
    ):
        raise EmailConfigurationError(
            "MAIL_USERNAME and MAIL_PASSWORD must be configured"
        )

    return ConnectionConfig(
        MAIL_USERNAME=settings.mail_username,
        MAIL_PASSWORD=settings.mail_password,
        MAIL_FROM=settings.mail_from,
        MAIL_PORT=settings.mail_port,
        MAIL_SERVER=settings.mail_server,
        MAIL_FROM_NAME=settings.mail_from_name,
        MAIL_STARTTLS=settings.mail_starttls,
        MAIL_SSL_TLS=settings.mail_ssl_tls,
        USE_CREDENTIALS=settings.mail_use_credentials,
        VALIDATE_CERTS=settings.mail_validate_certs,
        TEMPLATE_FOLDER=Path(__file__).parent / "templates",
    )


async def send_password_reset_email(
    email: EmailStr,
    username: str,
    token: str,
) -> None:
    message = MessageSchema(
        subject="Reset your BookPulse password",
        recipients=[NameEmail(name=username, email=str(email))],
        template_body={"username": username, "token": token},
        subtype=MessageType.html,
    )
    await FastMail(_connection_config()).send_message(
        message,
        template_name="password_reset.html",
    )
