from app.core.config import get_settings
from fastapi_mail import FastMail, MessageSchema, MessageType
from pydantic import EmailStr, NameEmail


async def send_password_reset_email(
    email: EmailStr,
    username: str,
    token: str,
) -> bool:
    message = MessageSchema(
        subject="Reset your BookPulse password",
        recipients=[NameEmail(name=username, email=str(email))],
        template_body={"username": username, "token": token},
        subtype=MessageType.html,
    )
    try:
        await FastMail(get_settings().email_configuration).send_message(
            message,
            template_name="password_reset.html",
        )
        return True
    except Exception:
        return False
