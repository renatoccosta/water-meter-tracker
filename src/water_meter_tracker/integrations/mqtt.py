"""Retained Discovery and physical readings. No consumption state class."""

import json
import logging
import ssl
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from threading import Event
from time import monotonic

from paho.mqtt import client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
from pydantic import BaseModel, ConfigDict, SecretStr

from ..config import Settings
from ..domain import Reading
from ..services import Tracker

_LOG = logging.getLogger(__name__)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    username: SecretStr
    password: SecretStr


def credentials(settings: Settings) -> Credentials | None:
    if settings.mqtt_credentials_file:
        data = Credentials.model_validate_json(Path(settings.mqtt_credentials_file).read_bytes())
        if not data.username.get_secret_value().strip() or not data.password.get_secret_value():
            raise ValueError("empty_mqtt_credentials")
        return data
    if settings.mqtt_username:
        return Credentials(
            username=SecretStr(settings.mqtt_username), password=settings.mqtt_password
        )
    return None


def messages(settings: Settings, reading: Reading | None) -> dict[str, str]:
    prefix = settings.mqtt_prefix
    uid = "wmt_" + sha256(prefix.encode()).hexdigest()[:16]
    result: dict[str, str] = {}
    for key, name, options in (
        ("value", "Meter reading", {"unit_of_measurement": "m³", "device_class": "water"}),
        ("measured", "Last measurement", {"device_class": "timestamp"}),
        ("source", "Reading source", {}),
    ):
        result[f"{settings.discovery_prefix}/sensor/{uid}/{key}/config"] = json.dumps(
            {
                "unique_id": f"{uid}_{key}",
                "name": name,
                "device": {"identifiers": [uid], "name": "Water Meter Tracker"},
                "state_topic": prefix + "state",
                "availability_topic": prefix + "availability",
                "value_template": "{{ value_json." + key + " | default(None) }}",
                **options,
            }
        )
    result[prefix + "state"] = json.dumps(
        {
            "value": format(Decimal(reading.ml).scaleb(-6), "f"),
            "measured": reading.measured.isoformat(),
            "source": reading.source.value,
            "adapter": reading.adapter,
        }
        if reading
        else {"value": None, "measured": None, "source": None}
    )
    result[prefix + "availability"] = "online"
    return result


def _pump(client: mqtt.Client) -> None:
    if client.loop(timeout=0.25) != mqtt.MQTT_ERR_SUCCESS:
        raise ConnectionError("mqtt_disconnected")


def _publish(client: mqtt.Client, topic: str, payload: str) -> None:
    info = client.publish(topic, payload, qos=1, retain=True)
    deadline = monotonic() + 5
    while not info.is_published():
        if monotonic() >= deadline:
            raise TimeoutError("mqtt_ack_timeout")
        _pump(client)


def _session(tracker: Tracker, settings: Settings, stop: Event) -> None:
    client = mqtt.Client(CallbackAPIVersion.VERSION2)
    client.connect_timeout = 5
    availability = settings.mqtt_prefix + "availability"
    client.will_set(availability, "offline", qos=1, retain=True)
    if settings.mqtt_tls:
        # Paho 2.2 omits the SSLContext parameter annotation.
        context = ssl.create_default_context()
        client.tls_set_context(context)  # pyright: ignore[reportUnknownMemberType]
    auth = credentials(settings)
    if auth:
        client.username_pw_set(auth.username.get_secret_value(), auth.password.get_secret_value())
    try:
        client.connect(settings.mqtt_host, settings.mqtt_port, keepalive=30)
        deadline = monotonic() + 5
        while not client.is_connected():
            if monotonic() >= deadline:
                raise TimeoutError("mqtt_connect_timeout")
            _pump(client)
        while not stop.is_set():
            points = tracker.points(settings.unit, settings.channel)
            for topic, payload in messages(
                settings, points[-1].reading if points else None
            ).items():
                _publish(client, topic, payload)
            deadline = monotonic() + settings.sync_seconds
            while not stop.is_set() and monotonic() < deadline:
                _pump(client)
    finally:
        if client.is_connected():
            _publish(client, availability, "offline")
        client.disconnect()


def run(tracker: Tracker, settings: Settings, stop: Event) -> None:
    delay = 1
    while not stop.is_set():
        try:
            _session(tracker, settings, stop)
        except Exception as error:
            _LOG.warning("MQTT retry in %ss (%s)", delay, type(error).__name__)
            stop.wait(delay)
            delay = min(60, delay * 2)
