import re
from typing import Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="WMT_", hide_input_in_errors=True)

    database_path: str = "data/water.sqlite3"
    api_token: SecretStr = SecretStr("")
    mqtt_prefix: str = "water_meter_tracker/dev/"
    cost_enabled: bool = False
    cost_statistic_id: str = "water_meter_tracker:dev_water_cost"
    water_statistic_id: str = "water_meter_tracker:dev_water"
    timezone: str = "UTC"
    unit: str = ""
    channel: str = "main"
    sync_seconds: int = Field(default=60, ge=5, le=86400)
    hidroluz_enabled: bool = False
    hidroluz_credentials_file: str = "/run/secrets/hidroluz.json"
    hidroluz_schedule: str = Field(default="08:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    reading_stale_days: int = Field(default=35, ge=1, le=36500)
    ha_enabled: bool = False
    ha_url: str = ""
    ha_credentials_file: str = ""
    ha_token: SecretStr = SecretStr("")
    mqtt_enabled: bool = False
    mqtt_host: str = ""
    mqtt_port: int = Field(default=1883, ge=1, le=65535)
    mqtt_tls: bool = False
    mqtt_credentials_file: str = ""
    mqtt_username: str = ""
    mqtt_password: SecretStr = SecretStr("")
    discovery_prefix: str = "homeassistant"

    @model_validator(mode="after")
    def validate_integrations(self) -> Self:
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as error:
            raise ValueError("Invalid timezone") from error
        if self.ha_enabled or self.mqtt_enabled or self.hidroluz_enabled:
            if not self.unit.strip() or not self.channel.strip():
                raise ValueError("Select a unit and channel")
        if self.cost_enabled and (
            not self.ha_enabled
            or self.cost_statistic_id == self.water_statistic_id
            or not re.fullmatch(r"water_meter_tracker:[a-z0-9_]+", self.cost_statistic_id)
        ):
            raise ValueError("Invalid cost statistics configuration")
        if self.ha_enabled:
            url = urlsplit(self.ha_url)
            if (
                url.scheme not in {"ws", "wss"}
                or not url.hostname
                or url.username is not None
                or url.query
                or url.fragment
                or not (self.ha_credentials_file or self.ha_token.get_secret_value())
                or not re.fullmatch(r"water_meter_tracker:[a-z0-9_]+", self.water_statistic_id)
            ):
                raise ValueError("Invalid Home Assistant configuration")
        if self.mqtt_enabled:
            if (
                not self.mqtt_host.strip()
                or not re.fullmatch(r"([\w-]+/)+", self.mqtt_prefix)
                or not re.fullmatch(r"[\w-]+", self.discovery_prefix)
                or (self.mqtt_password.get_secret_value() and not self.mqtt_username)
            ):
                raise ValueError("Invalid MQTT configuration")
        return self
