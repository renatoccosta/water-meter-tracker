"""Retained Discovery and physical readings. No consumption state class."""

import json
import logging
import ssl
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Any
from zoneinfo import ZoneInfo

from paho.mqtt import client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
from pydantic import BaseModel, ConfigDict, SecretStr

from ..billing_store import BillingStore
from ..billing_views import Billing, Summary
from ..config import Settings
from ..diagnostics import Diagnostics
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


def _session(tracker: Tracker, settings: Settings, stop: Event, diag: Diagnostics) -> None:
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
        zone = ZoneInfo(settings.timezone)
        store = BillingStore(tracker.engine, settings.unit, settings.channel)
        discover = True
        while not stop.is_set():
            points = tracker.points(settings.unit, settings.channel)
            for topic, payload in messages(
                settings, points[-1].reading if points else None
            ).items():
                _publish(client, topic, payload)
            # Discovery is retained. Republish metadata on reconnect, not every tick.
            if discover:
                for topic, payload in (
                    diagnostic_discovery(settings) | financial_discovery(settings)
                ).items():
                    _publish(client, topic, payload)
                discover = False
            summary = Billing(store, zone, datetime.now(zone).date()).summary()
            _publish(client, settings.mqtt_prefix + "billing", financial_state(summary))
            diag.finish("mqtt")
            _publish(
                client,
                settings.mqtt_prefix + "diagnostics",
                diagnostic_state(diag.snapshot(points=points)),
            )
            deadline = monotonic() + settings.sync_seconds
            while not stop.is_set() and monotonic() < deadline:
                _pump(client)
    finally:
        if client.is_connected():
            _publish(client, availability, "offline")
        client.disconnect()


def run(tracker: Tracker, settings: Settings, stop: Event, diag: Diagnostics) -> None:
    delay = 1
    while not stop.is_set():
        try:
            diag.start("mqtt")
            _session(tracker, settings, stop, diag)
        except Exception as error:
            diag.finish("mqtt", "delivery_failed")
            _LOG.warning("MQTT retry in %ss (%s)", delay, type(error).__name__)
            stop.wait(delay)
            delay = min(60, delay * 2)


def diagnostic_state(snapshot: dict[str, Any]) -> str:
    data: dict[str, Any] = {k: v for k, v in snapshot.items() if k != "integrations"}
    for name, result in snapshot["integrations"].items():
        data.update({f"{name}_{k}": v for k, v in result.items()})
    for key in ("reading_stale", "hidroluz_continuous_flow"):
        if data.get(key) is not None:
            data[key] = "ON" if data[key] else "OFF"
    return json.dumps(data)


def diagnostic_discovery(settings: Settings) -> dict[str, str]:
    prefix = settings.mqtt_prefix
    uid = "wmt_" + sha256(prefix.encode()).hexdigest()[:16]
    topic = prefix + "diagnostics"
    fields = {
        "status": "Service status",
        "version": "Version",
        "started_at": "Started",
        "reading_age_days": "Reading age",
        "reading_stale": "Reading stale",
        "hidroluz_status": "Hidroluz status",
        "hidroluz_last_attempt": "Hidroluz last attempt",
        "hidroluz_last_success": "Hidroluz last success",
        "hidroluz_next_poll": "Hidroluz next poll",
        "hidroluz_retry_at": "Hidroluz retry",
        "hidroluz_last_import": "Hidroluz last import",
        "hidroluz_added": "Hidroluz readings added",
        "hidroluz_conflicts": "Hidroluz conflicts",
        "hidroluz_continuous_flow": "Continuous flow reported",
        "hidroluz_consecutive_failures": "Hidroluz consecutive failures",
        "hidroluz_last_error": "Hidroluz last error",
        "home_assistant_status": "Statistics status",
        "home_assistant_last_success": "Statistics last success",
        "home_assistant_last_verified_hour": "Statistics verified hour",
        "home_assistant_consecutive_failures": "Statistics consecutive failures",
        "home_assistant_last_error": "Statistics last error",
    }
    if settings.cost_enabled:
        fields.update(
            costs_status="Cost sync status",
            costs_last_error="Cost sync last error",
            costs_pending_hours="Pending cost hours",
            costs_oldest_pending_hour="Oldest pending cost hour",
            costs_last_verified_hour="Verified cost hour",
            costs_last_success="Cost sync last success",
            costs_consecutive_failures="Cost sync consecutive failures",
        )
    result_messages: dict[str, str] = {}
    for key, label in fields.items():
        binary = key in ("reading_stale", "hidroluz_continuous_flow")
        component = "binary_sensor" if binary else "sensor"
        options: dict[str, Any] = {"entity_category": "diagnostic"}
        if binary:
            if key == "hidroluz_continuous_flow":
                options = {}
        elif key.endswith(("_at", "_attempt", "_success", "_poll", "_import", "_hour")):
            options["device_class"] = "timestamp"
        elif key == "reading_age_days":
            options["unit_of_measurement"] = "d"
        result_messages[f"{settings.discovery_prefix}/{component}/{uid}/{key}/config"] = json.dumps(
            {
                "unique_id": f"{uid}_{key}",
                "name": label,
                "device": {"identifiers": [uid], "name": "Water Meter Tracker"},
                "state_topic": topic,
                "availability_topic": prefix + "availability",
                "value_template": "{{ value_json." + key + " | default(None) }}",
                **options,
            }
        )
    return result_messages


_FINANCIAL = {
    "cycle_volume": ("Current cycle consumption", "m³"),
    "cycle_estimate": ("Current cycle estimate", "BRL"),
    "marginal_rate": ("Marginal rate", "BRL/m³"),
    "tier": ("Current tariff tier", None),
    "tier_remaining": ("Remaining tier volume", "m³"),
    "provider_cost": ("Last provider cost", "BRL"),
    "invoice_cost": ("Last invoice cost", "BRL"),
    "selected_cost": ("Last closed cycle cost", "BRL"),
    "cost_source": ("Last closed cycle source", None),
    "pending_invoices": ("Pending invoices", None),
    "billing_discrepancies": ("Billing discrepancies", None),
    "billing_conflicts": ("Billing conflicts", None),
    "tariff_status": ("Tariff status", None),
}


def financial_state(summary: Summary) -> str:
    """Publish aggregates only, never document references or account identifiers."""

    def money(cents: int | None) -> str | None:
        return None if cents is None else f"{cents // 100}.{cents % 100:02d}"

    current = summary.current
    last = summary.last_closed
    return json.dumps(
        {
            "cycle_volume": format(Decimal(current.volume_ml).scaleb(-6), "f") if current else None,
            "cycle_estimate": money(current.amount_cents) if current else None,
            "marginal_rate": format(summary.rate_brl, "f")
            if summary.rate_brl is not None
            else None,
            "tier": summary.tier,
            "tier_remaining": format(summary.remaining_m3, "f")
            if summary.remaining_m3 is not None
            else None,
            "provider_cost": money(summary.latest_provider.amount_cents)
            if summary.latest_provider
            else None,
            "invoice_cost": money(summary.latest_invoice.amount_cents)
            if summary.latest_invoice
            else None,
            "selected_cost": money(last.amount_cents) if last else None,
            "cost_source": last.source if last else None,
            "pending_invoices": len(summary.awaiting_invoice),
            "billing_discrepancies": len(summary.discrepancies),
            "billing_conflicts": len(summary.conflicts),
            "tariff_status": "active" if summary.tariff else "missing",
        }
    )


def financial_discovery(settings: Settings) -> dict[str, str]:
    prefix = settings.mqtt_prefix
    uid = "wmt_" + sha256(prefix.encode()).hexdigest()[:16]
    result: dict[str, str] = {}
    for key, (name, unit) in _FINANCIAL.items():
        config: dict[str, Any] = {
            "unique_id": f"{uid}_{key}",
            "name": name,
            "device": {"identifiers": [uid], "name": "Water Meter Tracker"},
            "state_topic": prefix + "billing",
            "availability_topic": prefix + "availability",
            "value_template": "{{ value_json." + key + " | default(None) }}",
        }
        if unit:
            config["unit_of_measurement"] = unit
        if unit == "BRL":
            config["device_class"] = "monetary"
        result[f"{settings.discovery_prefix}/sensor/{uid}/{key}/config"] = json.dumps(config)
    return result
