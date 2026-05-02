import os
import re
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional
import logging

from api.models.settings import UserSettings, NotificationChannel

logger = logging.getLogger(__name__)


def _validate_e164_phone(phone: str) -> bool:
    """Validate phone number in E.164 format (+1234567890)."""
    pattern = r'^\+\d{1,15}$'
    return bool(re.match(pattern, phone))


async def send_sms(to: str, body: str) -> bool:
    """
    Send SMS via Twilio.

    Args:
        to: Phone number in E.164 format
        body: Message body

    Returns:
        True if successful, False otherwise
    """
    if not _validate_e164_phone(to):
        logger.error("Invalid phone number format")
        return False

    try:
        # Import Twilio client lazily to avoid dependency issues in tests
        from twilio.rest import Client

        account_sid = os.getenv("TWILIO_ACCOUNT_SID")
        auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        from_number = os.getenv("TWILIO_PHONE_NUMBER")

        if not all([account_sid, auth_token, from_number]):
            logger.error("Missing Twilio configuration")
            return False

        client = Client(account_sid, auth_token)
        message = client.messages.create(
            body=body,
            from_=from_number,
            to=to
        )
        logger.info(f"SMS sent with message SID: {message.sid}")
        return True
    except Exception as e:
        logger.error(f"Failed to send SMS: {str(e)}")
        return False


async def send_email(to: str, subject: str, body: str) -> bool:
    """
    Send email via SMTP.

    Args:
        to: Email address
        subject: Email subject
        body: Email body

    Returns:
        True if successful, False otherwise
    """
    try:
        smtp_host = os.getenv("SMTP_HOST")
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_user = os.getenv("SMTP_USER")
        smtp_password = os.getenv("SMTP_PASSWORD")
        smtp_from = os.getenv("SMTP_FROM_EMAIL")

        if not all([smtp_host, smtp_user, smtp_password, smtp_from]):
            logger.error("Missing SMTP configuration")
            return False

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = smtp_from
        msg["To"] = to

        msg.attach(MIMEText(body, "html"))

        with smtplib.SMTP(smtp_host, smtp_port) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.sendmail(smtp_from, to, msg.as_string())

        logger.info(f"Email sent to user")
        return True
    except Exception as e:
        logger.error(f"Failed to send email: {str(e)}")
        return False


async def notify_user(settings: UserSettings, subject: str, body: str) -> bool:
    """
    Route notification based on user settings.

    Args:
        settings: User notification settings
        subject: Notification subject
        body: Notification body

    Returns:
        True if at least one notification was sent successfully
    """
    channel = settings.notification_channel
    success = False

    if channel in [NotificationChannel.SMS, NotificationChannel.BOTH]:
        if settings.phone:
            success = await send_sms(settings.phone, body) or success
        else:
            logger.warning("SMS channel requested but no phone number provided")

    if channel in [NotificationChannel.EMAIL, NotificationChannel.BOTH]:
        if settings.email:
            success = await send_email(settings.email, subject, body) or success
        else:
            logger.warning("Email channel requested but no email address provided")

    if channel == NotificationChannel.NONE:
        logger.info("Notification routing disabled for user")
        return True

    return success
