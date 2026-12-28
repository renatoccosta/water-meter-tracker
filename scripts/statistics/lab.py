"""Create two ephemeral users only inside the disposable test instance."""

from pathlib import Path

from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.core import HomeAssistant


async def async_setup(hass: HomeAssistant, config: dict[str, object]) -> bool:
    for name, group in (("admin", GROUP_ID_ADMIN), ("member", GROUP_ID_USER)):
        user = await hass.auth.async_create_user(name, group_ids=[group])
        refresh = await hass.auth.async_create_refresh_token(user, client_id="http://localhost/")
        token = hass.auth.async_create_access_token(refresh)
        await hass.async_add_executor_job(Path(f"/config/{name}").write_text, token)
    return True
