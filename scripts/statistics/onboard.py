"""Complete the first-run wizard on the disposable loopback instance."""

import secrets
import time

import requests

base = "http://127.0.0.1:8123"
client = base + "/"
for _ in range(90):
    try:
        if requests.get(base + "/api/onboarding", timeout=2).ok:
            break
    except requests.ConnectionError:
        pass
    time.sleep(1)
else:
    raise TimeoutError("Onboarding unavailable")

response = requests.post(
    base + "/api/onboarding/users",
    json={
        "name": "Lab Owner",
        "username": "labowner",
        "password": secrets.token_urlsafe(),
        "language": "en",
        "client_id": client,
    },
    timeout=30,
)
response.raise_for_status()
token = requests.post(
    base + "/auth/token",
    data={
        "client_id": client,
        "grant_type": "authorization_code",
        "code": response.json()["auth_code"],
    },
    timeout=10,
).json()["access_token"]
for step in ("core_config", "analytics", "integration"):
    response = requests.post(
        base + "/api/onboarding/" + step,
        headers={"Authorization": "Bearer " + token},
        json={"client_id": client, "redirect_uri": client} if step == "integration" else {},
        timeout=60,
    )
    response.raise_for_status()
