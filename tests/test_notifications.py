import pytest
from unittest.mock import AsyncMock, MagicMock, patch, call
from api.services.notifications import send_sms, send_email, notify_user, _validate_e164_phone
from api.models.settings import UserSettings, NotificationChannel


class TestPhoneValidation:
    """Test E.164 phone number validation."""

    def test_valid_e164_phone(self):
        """Valid E.164 format should pass."""
        assert _validate_e164_phone("+12125551234") is True
        assert _validate_e164_phone("+441632960000") is True
        assert _validate_e164_phone("+86 13900000000") is False  # space not allowed
        assert _validate_e164_phone("+1") is False  # too short

    def test_invalid_phone_format(self):
        """Invalid formats should fail."""
        assert _validate_e164_phone("12125551234") is False  # no +
        assert _validate_e164_phone("+1-212-555-1234") is False  # dashes
        assert _validate_e164_phone("") is False
        assert _validate_e164_phone("+abc") is False

    def test_phone_with_special_chars(self):
        """Phone numbers with special characters should fail."""
        assert _validate_e164_phone("+(12)125551234") is False
        assert _validate_e164_phone("+1 (212) 555-1234") is False


class TestSendSMS:
    """Test SMS sending via Twilio."""

    @pytest.mark.asyncio
    async def test_send_sms_success(self):
        """Successfully send SMS with valid credentials."""
        with patch.dict("os.environ", {
            "TWILIO_ACCOUNT_SID": "test_sid",
            "TWILIO_AUTH_TOKEN": "test_token",
            "TWILIO_PHONE_NUMBER": "+12125551111"
        }):
            mock_message = MagicMock()
            mock_message.sid = "test_sid_123"
            mock_client = MagicMock()
            mock_client.messages.create.return_value = mock_message

            with patch("api.services.notifications.Client", return_value=mock_client):
                result = await send_sms("+12125552222", "Test message")
                assert result is True
                mock_client.messages.create.assert_called_once_with(
                    body="Test message",
                    from_="+12125551111",
                    to="+12125552222"
                )

    @pytest.mark.asyncio
    async def test_send_sms_invalid_phone(self):
        """SMS fails with invalid phone number."""
        result = await send_sms("12125551234", "Test")
        assert result is False

    @pytest.mark.asyncio
    async def test_send_sms_missing_config(self):
        """SMS fails when Twilio config is missing."""
        with patch.dict("os.environ", {}, clear=True):
            result = await send_sms("+12125552222", "Test")
            assert result is False

    @pytest.mark.asyncio
    async def test_send_sms_twilio_error(self):
        """SMS fails gracefully on Twilio error."""
        with patch.dict("os.environ", {
            "TWILIO_ACCOUNT_SID": "test_sid",
            "TWILIO_AUTH_TOKEN": "test_token",
            "TWILIO_PHONE_NUMBER": "+12125551111"
        }):
            with patch("api.services.notifications.Client", side_effect=Exception("Twilio error")):
                result = await send_sms("+12125552222", "Test")
                assert result is False

    @pytest.mark.asyncio
    async def test_send_sms_does_not_log_phone(self):
        """SMS handler should never log the phone number."""
        with patch.dict("os.environ", {
            "TWILIO_ACCOUNT_SID": "test_sid",
            "TWILIO_AUTH_TOKEN": "test_token",
            "TWILIO_PHONE_NUMBER": "+12125551111"
        }):
            mock_message = MagicMock()
            mock_message.sid = "test_sid_123"
            mock_client = MagicMock()
            mock_client.messages.create.return_value = mock_message

            with patch("api.services.notifications.Client", return_value=mock_client):
                with patch("api.services.notifications.logger") as mock_logger:
                    await send_sms("+12125552222", "Test message")
                    # Check that phone number was never logged
                    for call_obj in mock_logger.method_calls:
                        assert "+12125552222" not in str(call_obj)


class TestSendEmail:
    """Test email sending via SMTP."""

    @pytest.mark.asyncio
    async def test_send_email_success(self):
        """Successfully send email with valid SMTP config."""
        with patch.dict("os.environ", {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
            "SMTP_USER": "user@example.com",
            "SMTP_PASSWORD": "password",
            "SMTP_FROM_EMAIL": "noreply@ctud.com"
        }):
            with patch("api.services.notifications.smtplib.SMTP") as mock_smtp:
                mock_server = MagicMock()
                mock_smtp.return_value.__enter__.return_value = mock_server

                result = await send_email("test@example.com", "Test Subject", "<p>Test body</p>")
                assert result is True
                mock_server.starttls.assert_called_once()
                mock_server.login.assert_called_once_with("user@example.com", "password")
                mock_server.sendmail.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_email_missing_config(self):
        """Email fails when SMTP config is missing."""
        with patch.dict("os.environ", {}, clear=True):
            result = await send_email("test@example.com", "Test", "Body")
            assert result is False

    @pytest.mark.asyncio
    async def test_send_email_smtp_error(self):
        """Email fails gracefully on SMTP error."""
        with patch.dict("os.environ", {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
            "SMTP_USER": "user@example.com",
            "SMTP_PASSWORD": "password",
            "SMTP_FROM_EMAIL": "noreply@ctud.com"
        }):
            with patch("api.services.notifications.smtplib.SMTP", side_effect=Exception("SMTP error")):
                result = await send_email("test@example.com", "Test", "Body")
                assert result is False

    @pytest.mark.asyncio
    async def test_send_email_does_not_log_email(self):
        """Email handler should never log the email address."""
        with patch.dict("os.environ", {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
            "SMTP_USER": "user@example.com",
            "SMTP_PASSWORD": "password",
            "SMTP_FROM_EMAIL": "noreply@ctud.com"
        }):
            with patch("api.services.notifications.smtplib.SMTP") as mock_smtp:
                mock_server = MagicMock()
                mock_smtp.return_value.__enter__.return_value = mock_server

                with patch("api.services.notifications.logger") as mock_logger:
                    await send_email("test@example.com", "Test", "Body")
                    # Check that email was never logged
                    for call_obj in mock_logger.method_calls:
                        assert "test@example.com" not in str(call_obj)


class TestNotifyUser:
    """Test user notification routing."""

    @pytest.mark.asyncio
    async def test_notify_via_sms(self):
        """User with SMS channel gets SMS notification."""
        settings = UserSettings(
            notification_channel=NotificationChannel.SMS,
            phone="+12125552222"
        )

        with patch("api.services.notifications.send_sms", new_callable=AsyncMock) as mock_sms:
            with patch("api.services.notifications.send_email", new_callable=AsyncMock):
                mock_sms.return_value = True
                result = await notify_user(settings, "Subject", "Body")
                assert result is True
                mock_sms.assert_called_once()

    @pytest.mark.asyncio
    async def test_notify_via_email(self):
        """User with EMAIL channel gets email notification."""
        settings = UserSettings(
            notification_channel=NotificationChannel.EMAIL,
            email="test@example.com"
        )

        with patch("api.services.notifications.send_email", new_callable=AsyncMock) as mock_email:
            with patch("api.services.notifications.send_sms", new_callable=AsyncMock):
                mock_email.return_value = True
                result = await notify_user(settings, "Subject", "Body")
                assert result is True
                mock_email.assert_called_once()

    @pytest.mark.asyncio
    async def test_notify_via_both(self):
        """User with BOTH channel gets SMS and email."""
        settings = UserSettings(
            notification_channel=NotificationChannel.BOTH,
            email="test@example.com",
            phone="+12125552222"
        )

        with patch("api.services.notifications.send_sms", new_callable=AsyncMock) as mock_sms:
            with patch("api.services.notifications.send_email", new_callable=AsyncMock) as mock_email:
                mock_sms.return_value = True
                mock_email.return_value = True
                result = await notify_user(settings, "Subject", "Body")
                assert result is True
                mock_sms.assert_called_once()
                mock_email.assert_called_once()

    @pytest.mark.asyncio
    async def test_notify_none_channel(self):
        """User with NONE channel doesn't receive notifications."""
        settings = UserSettings(notification_channel=NotificationChannel.NONE)

        with patch("api.services.notifications.send_sms", new_callable=AsyncMock) as mock_sms:
            with patch("api.services.notifications.send_email", new_callable=AsyncMock) as mock_email:
                result = await notify_user(settings, "Subject", "Body")
                assert result is True
                mock_sms.assert_not_called()
                mock_email.assert_not_called()

    @pytest.mark.asyncio
    async def test_notify_sms_no_phone(self):
        """SMS notification fails gracefully when phone not provided."""
        settings = UserSettings(
            notification_channel=NotificationChannel.SMS,
            phone=None
        )

        with patch("api.services.notifications.send_sms", new_callable=AsyncMock) as mock_sms:
            result = await notify_user(settings, "Subject", "Body")
            # Should return False when channel needs phone but none provided
            assert result is False
            mock_sms.assert_not_called()

    @pytest.mark.asyncio
    async def test_notify_email_no_email(self):
        """Email notification fails gracefully when email not provided."""
        settings = UserSettings(
            notification_channel=NotificationChannel.EMAIL,
            email=None
        )

        with patch("api.services.notifications.send_email", new_callable=AsyncMock):
            result = await notify_user(settings, "Subject", "Body")
            assert result is False

    @pytest.mark.asyncio
    async def test_notify_both_partial_success(self):
        """BOTH channel succeeds if at least one succeeds."""
        settings = UserSettings(
            notification_channel=NotificationChannel.BOTH,
            email="test@example.com",
            phone="+12125552222"
        )

        with patch("api.services.notifications.send_sms", new_callable=AsyncMock) as mock_sms:
            with patch("api.services.notifications.send_email", new_callable=AsyncMock) as mock_email:
                mock_sms.return_value = False
                mock_email.return_value = True
                result = await notify_user(settings, "Subject", "Body")
                assert result is True


class TestNotificationChannelEnum:
    """Test NotificationChannel enum."""

    def test_notification_channel_values(self):
        """NotificationChannel should have all expected values."""
        assert NotificationChannel.SMS == "sms"
        assert NotificationChannel.EMAIL == "email"
        assert NotificationChannel.BOTH == "both"
        assert NotificationChannel.NONE == "none"

    def test_notification_channel_members(self):
        """All members should be accessible."""
        members = [e.value for e in NotificationChannel]
        assert "sms" in members
        assert "email" in members
        assert "both" in members
        assert "none" in members


class TestUserSettingsDefaults:
    """Test UserSettings model defaults."""

    def test_user_settings_defaults(self):
        """UserSettings should have sensible defaults."""
        settings = UserSettings()
        assert settings.notification_channel == NotificationChannel.EMAIL
        assert settings.email is None
        assert settings.phone is None
        assert settings.timezone == "America/Denver"
        assert settings.anthropic_key_stored is False
        assert settings.budget_alerts == []

    def test_user_settings_with_values(self):
        """UserSettings should accept all parameters."""
        settings = UserSettings(
            notification_channel=NotificationChannel.BOTH,
            email="test@example.com",
            phone="+12125552222",
            timezone="America/New_York",
            anthropic_key_stored=True,
            budget_alerts=[]
        )
        assert settings.notification_channel == NotificationChannel.BOTH
        assert settings.email == "test@example.com"
        assert settings.phone == "+12125552222"
        assert settings.timezone == "America/New_York"
        assert settings.anthropic_key_stored is True
