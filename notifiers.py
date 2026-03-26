"""Notificatie backends voor alarm meldingen."""

import logging
import threading
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class Notifier(ABC):
    """Abstracte basis voor notificatie backends."""

    @abstractmethod
    def send(self, relay_name: str, message: str) -> None:
        ...


class TelegramNotifier(Notifier):
    """Verstuurt alarm meldingen via Telegram."""

    def __init__(self, bot_token: str, recipients: list[str]):
        import telegram
        self.bot = telegram.Bot(token=bot_token)
        self.recipients = recipients

    def send(self, relay_name: str, message: str) -> None:
        import asyncio
        loop = asyncio.new_event_loop()
        try:
            for chat_id in self.recipients:
                try:
                    loop.run_until_complete(
                        self.bot.send_message(chat_id=chat_id, text=message, parse_mode="HTML")
                    )
                    logger.info("Telegram bericht verstuurd naar %s", chat_id)
                except Exception:
                    logger.exception("Telegram verzending mislukt naar %s", chat_id)
        finally:
            loop.close()


class SMSNotifier(Notifier):
    """Verstuurt alarm meldingen via SMS (Twilio)."""

    def __init__(self, account_sid: str, auth_token: str, from_number: str, recipients: list[str]):
        from twilio.rest import Client
        self.client = Client(account_sid, auth_token)
        self.from_number = from_number
        self.recipients = recipients

    def send(self, relay_name: str, message: str) -> None:
        for number in self.recipients:
            try:
                self.client.messages.create(
                    body=message,
                    from_=self.from_number,
                    to=number,
                )
                logger.info("SMS verstuurd naar %s", number)
            except Exception:
                logger.exception("SMS verzending mislukt naar %s", number)


class EmailNotifier(Notifier):
    """Verstuurt alarm meldingen via email (SMTP/Gmail)."""

    def __init__(self, smtp_host: str, smtp_port: int, username: str, password: str,
                 from_addr: str, recipients: list[str]):
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.username = username
        self.password = password
        self.from_addr = from_addr
        self.recipients = recipients

    def send(self, relay_name: str, message: str) -> None:
        import smtplib
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText

        plain = message.replace("<b>", "").replace("</b>", "")
        html_body = message.replace("\n", "<br>")

        for recipient in self.recipients:
            try:
                msg = MIMEMultipart("alternative")
                msg["Subject"] = f"ALARM - {relay_name}"
                msg["From"] = self.from_addr
                msg["To"] = recipient
                msg.attach(MIMEText(plain, "plain"))
                msg.attach(MIMEText(html_body, "html"))

                with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
                    server.starttls()
                    server.login(self.username, self.password)
                    server.sendmail(self.from_addr, recipient, msg.as_string())
                logger.info("Email verstuurd naar %s", recipient)
            except Exception:
                logger.exception("Email verzending mislukt naar %s", recipient)


class ConsoleNotifier(Notifier):
    """Logt alarm meldingen naar de console (voor ontwikkeling/testen)."""

    def send(self, relay_name: str, message: str) -> None:
        clean = message.replace("<b>", "").replace("</b>", "")
        logger.info(">>> NOTIFICATIE: %s", clean.replace("\n", " | "))


class NotificationManager:
    """Beheert meerdere notificatie backends en verstuurt naar allemaal."""

    def __init__(self):
        self.notifiers: list[Notifier] = []

    def add(self, notifier: Notifier) -> None:
        self.notifiers.append(notifier)

    def send_all(self, relay_name: str, message: str) -> None:
        if not self.notifiers:
            logger.warning("Geen notifiers geconfigureerd")
            return
        for notifier in self.notifiers:
            t = threading.Thread(target=self._send_safe, args=(notifier, relay_name, message), daemon=True)
            t.start()

    def _send_safe(self, notifier: Notifier, relay_name: str, message: str) -> None:
        try:
            notifier.send(relay_name, message)
        except Exception:
            logger.exception("Notificatie fout in %s", type(notifier).__name__)
