#!/usr/bin/env python3
"""EI413 Alarm Monitor - Hoofdapplicatie.

Monitort 3 GPIO relais contacten van een EI413 alarmcentrale,
geeft status weer op een dashboard, en verstuurt notificaties
via Telegram (en optioneel SMS).
"""

import logging
import signal
import sys
from datetime import datetime

import yaml
from flask import Flask, jsonify, render_template
from flask_socketio import SocketIO, emit

from event_log import EventLog
from gpio_monitor import GPIOMonitor
from notifiers import (
    ConsoleNotifier, EmailNotifier, NotificationManager, SMSNotifier, TelegramNotifier,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# --- Configuratie laden ---
with open("config.yaml") as f:
    config = yaml.safe_load(f)

# --- Flask + SocketIO ---
app = Flask(__name__)
app.config["SECRET_KEY"] = config["dashboard"]["secret_key"]
socketio = SocketIO(app, async_mode="eventlet", cors_allowed_origins="*")

# --- Event Log ---
event_log = EventLog(log_dir=config.get("log_dir", "./logs"))

# --- GPIO Monitor ---
monitor = GPIOMonitor(
    relays_config=config["gpio"],
    debounce_ms=config.get("debounce_ms", 200),
)

# --- Notificaties ---
notifications = NotificationManager()

email_cfg = config["notifications"].get("email", {})
if email_cfg.get("enabled") and email_cfg.get("username") and not email_cfg["username"].startswith("YOUR"):
    notifications.add(
        EmailNotifier(
            smtp_host=email_cfg["smtp_host"],
            smtp_port=email_cfg["smtp_port"],
            username=email_cfg["username"],
            password=email_cfg["password"],
            from_addr=email_cfg["from_addr"],
            recipients=email_cfg["recipients"],
        )
    )
    logger.info("Email notificaties actief (%s)", email_cfg["smtp_host"])

tg_cfg = config["notifications"].get("telegram", {})
if tg_cfg.get("enabled") and tg_cfg.get("bot_token") and not tg_cfg["bot_token"].startswith("YOUR"):
    notifications.add(TelegramNotifier(tg_cfg["bot_token"], tg_cfg["recipients"]))
    logger.info("Telegram notificaties actief")

sms_cfg = config["notifications"].get("sms", {})
if sms_cfg.get("enabled") and sms_cfg.get("account_sid") and not sms_cfg["account_sid"].startswith("YOUR"):
    notifications.add(
        SMSNotifier(
            sms_cfg["account_sid"],
            sms_cfg["auth_token"],
            sms_cfg["from_number"],
            sms_cfg["recipients"],
        )
    )
    logger.info("SMS notificaties actief")

if not notifications.notifiers:
    notifications.add(ConsoleNotifier())
    logger.info("Geen externe notifiers - console notifier actief (dev modus)")


# --- Relay change handler ---
def on_relay_change(relay_id, state):
    """Wordt aangeroepen bij elke relais statuswijziging."""
    data = {
        "relay_id": relay_id,
        "name": state.name,
        "is_closed": state.is_closed,
        "is_testing": state.is_testing,
        "timestamp": datetime.now().isoformat(),
    }
    # Schrijf naar event log
    event = "ALARM" if state.is_closed else "HERSTELD"
    event_log.write(relay_id, state.name, event, is_test=state.is_testing)

    # Stuur update naar alle dashboard clients
    socketio.emit("relay_changed", data)

    # Verstuur notificatie bij alarm (closed)
    if state.is_closed:
        message = (
            f"<b>ALARM - {state.name}</b>\n\n"
            f"{state.description}\n"
            f"Status: CLOSED (actief)\n"
            f"GPIO pin: {state.pin}\n"
            f"Tijd: {datetime.now().strftime('%d-%m-%Y %H:%M:%S')}\n"
            f"Trigger #{state.trigger_count}"
        )
        notifications.send_all(state.name, message)


monitor.on_change(on_relay_change)


# --- Routes ---
@app.route("/")
def dashboard():
    return render_template("dashboard.html")


@app.route("/api/status")
def api_status():
    return jsonify(monitor.get_all_states())


@app.route("/api/log")
def api_log():
    return jsonify(event_log.read_recent())


@app.route("/api/test/start/<relay_id>", methods=["POST"])
def api_test_relay(relay_id):
    if monitor.emulate_closed(relay_id):
        return jsonify({"ok": True, "relay_id": relay_id})
    return jsonify({"ok": False, "error": "Onbekend relais"}), 404


@app.route("/api/test/stop/<relay_id>", methods=["POST"])
def api_stop_test_relay(relay_id):
    if monitor.emulate_stop(relay_id):
        return jsonify({"ok": True, "relay_id": relay_id})
    return jsonify({"ok": False, "error": "Onbekend relais"}), 404


# --- SocketIO events ---
@socketio.on("connect")
def handle_connect():
    logger.info("Dashboard client verbonden")
    emit("relay_states", monitor.get_all_states())


@socketio.on("get_states")
def handle_get_states():
    emit("relay_states", monitor.get_all_states())


# --- Graceful shutdown ---
def shutdown_handler(sig, frame):
    logger.info("Afsluiten...")
    monitor.cleanup()
    sys.exit(0)


signal.signal(signal.SIGINT, shutdown_handler)
signal.signal(signal.SIGTERM, shutdown_handler)


if __name__ == "__main__":
    host = config["dashboard"]["host"]
    port = config["dashboard"]["port"]
    logger.info("Dashboard starten op %s:%d", host, port)
    socketio.run(app, host=host, port=port, debug=False)
