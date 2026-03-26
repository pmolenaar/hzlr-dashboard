"""GPIO monitor voor EI413 relais contacten."""

import logging
import platform
import threading
import time
from datetime import datetime

logger = logging.getLogger(__name__)

# Op niet-RPi platforms gebruiken we een stub
IS_RASPBERRY_PI = platform.machine() in ("aarch64", "armv7l")

if IS_RASPBERRY_PI:
    import RPi.GPIO as GPIO
else:
    logger.info("Geen Raspberry Pi gedetecteerd - GPIO simulatie actief")
    GPIO = None


class RelayState:
    """Houdt de status bij van een enkel relais."""

    def __init__(self, pin: int, name: str, description: str):
        self.pin = pin
        self.name = name
        self.description = description
        self.is_closed = False
        self.is_testing = False
        self.last_change: datetime | None = None
        self.trigger_count = 0


class GPIOMonitor:
    """Monitort GPIO pins en detecteert relais sluitingen."""

    def __init__(self, relays_config: dict, debounce_ms: int = 200):
        self.relays: dict[str, RelayState] = {}
        self.debounce_ms = debounce_ms
        self._callbacks: list = []
        self._lock = threading.Lock()

        for relay_id, cfg in relays_config.items():
            self.relays[relay_id] = RelayState(
                pin=cfg["pin"],
                name=cfg["name"],
                description=cfg.get("description", ""),
            )

        if IS_RASPBERRY_PI:
            self._setup_gpio()

    def _setup_gpio(self) -> None:
        GPIO.setmode(GPIO.BCM)
        for relay_id, state in self.relays.items():
            GPIO.setup(state.pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
            GPIO.add_event_detect(
                state.pin,
                GPIO.BOTH,
                callback=lambda channel, rid=relay_id: self._pin_changed(rid, channel),
                bouncetime=self.debounce_ms,
            )
            # Lees initiële status
            state.is_closed = GPIO.input(state.pin) == GPIO.LOW
            logger.info("GPIO %d (%s) initieel: %s", state.pin, state.name,
                        "CLOSED" if state.is_closed else "OPEN")

    def _pin_changed(self, relay_id: str, channel: int) -> None:
        if not IS_RASPBERRY_PI:
            return
        time.sleep(self.debounce_ms / 1000.0)
        new_state = GPIO.input(channel) == GPIO.LOW
        self._update_state(relay_id, new_state)

    def _update_state(self, relay_id: str, is_closed: bool) -> None:
        with self._lock:
            state = self.relays[relay_id]
            if state.is_closed == is_closed:
                return
            state.is_closed = is_closed
            state.last_change = datetime.now()
            if is_closed:
                state.trigger_count += 1
            logger.info("Relais %s (%s): %s", relay_id, state.name,
                        "CLOSED" if is_closed else "OPEN")
        # Callbacks buiten de lock
        for cb in self._callbacks:
            try:
                cb(relay_id, state)
            except Exception:
                logger.exception("Callback fout voor %s", relay_id)

    def on_change(self, callback) -> None:
        """Registreer een callback: callback(relay_id, RelayState)."""
        self._callbacks.append(callback)

    def emulate_closed(self, relay_id: str) -> bool:
        """Emuleer een 'closed' status voor test doeleinden."""
        if relay_id not in self.relays:
            return False
        logger.info("EMULATIE: Relais %s closed trigger", relay_id)
        with self._lock:
            self.relays[relay_id].is_testing = True
        self._update_state(relay_id, True)
        return True

    def emulate_stop(self, relay_id: str) -> bool:
        """Stop een lopende test emulatie."""
        if relay_id not in self.relays:
            return False
        logger.info("EMULATIE: Relais %s test gestopt", relay_id)
        self._update_state(relay_id, False)
        with self._lock:
            self.relays[relay_id].is_testing = False
        return True

    def get_all_states(self) -> dict:
        """Geeft huidige status van alle relais."""
        with self._lock:
            return {
                rid: {
                    "name": s.name,
                    "description": s.description,
                    "pin": s.pin,
                    "is_closed": s.is_closed,
                    "is_testing": s.is_testing,
                    "last_change": s.last_change.isoformat() if s.last_change else None,
                    "trigger_count": s.trigger_count,
                }
                for rid, s in self.relays.items()
            }

    def cleanup(self) -> None:
        if IS_RASPBERRY_PI:
            GPIO.cleanup()
