"""Exercise only the loopback API inside the Stage 1 container."""

import asyncio
import json
from decimal import Decimal
from itertools import count
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, ClientWebSocketResponse

WATER = "water_meter_tracker:dev_water"
COST = "water_meter_tracker:dev_water_cost"
START = "2024-01-01T00:00:00-03:00"
END = "2024-01-01T03:00:00-03:00"
IDS = count(1)
Payload = dict[str, Any]


async def call(
    ws: ClientWebSocketResponse, command: str, *, reject: bool = False, **data: Any
) -> Any:
    request_id = next(IDS)
    await ws.send_json({"id": request_id, "type": command, **data})
    reply = json.loads(await ws.receive_str(timeout=10), parse_float=Decimal)
    assert reply["id"] == request_id and reply["success"] != reject, reply
    return reply["error"]["code"] if reject else reply["result"]


async def connect(session: ClientSession, role: str) -> ClientWebSocketResponse:
    ws = await session.ws_connect("http://127.0.0.1:8123/api/websocket")
    hello = await ws.receive_json()
    assert hello["type"] == "auth_required" and hello["ha_version"] == "2026.12.3"
    token = Path("/config", role).read_text() if role else "invalid"
    await ws.send_json({"type": "auth", "access_token": token})
    assert (await ws.receive_json())["type"] == ("auth_ok" if role else "auth_invalid")
    return ws


def batch(stat: str, rows: list[tuple[str, int, int]]) -> Payload:
    water = stat == WATER
    return {
        "metadata": {
            "statistic_id": stat,
            "name": "Lab Water" if water else "Lab Cost",
            "source": "water_meter_tracker",
            "mean_type": 0,
            "has_sum": True,
            "unit_class": "volume" if water else None,
            "unit_of_measurement": "m³" if water else "BRL",
        },
        "stats": [{"start": t, "state": state, "sum": total} for t, state, total in rows],
    }


async def read(ws: ClientWebSocketResponse, period: str = "hour") -> Payload:
    return await call(
        ws,
        "recorder/statistics_during_period",
        start_time=START,
        end_time=END,
        statistic_ids=[WATER, COST],
        period=period,
        types=["state", "sum", "change"],
    )


async def verify(
    ws: ClientWebSocketResponse,
    expected: dict[str, list[tuple[int, int, int, int]]],
    period: str = "hour",
) -> None:
    # The write acknowledgement can precede the commit. Poll the public API.
    for _ in range(40):
        result = await read(ws, period)
        actual = {
            key: [(row["start"], row["state"], row["sum"], row["change"]) for row in rows]
            for key, rows in result.items()
        }
        if actual == expected:
            assert all(
                row["end"] - row["start"] == (3600000 if period == "hour" else 86400000)
                for rows in result.values()
                for row in rows
            )
            print(period, actual)
            return
        await asyncio.sleep(0.25)
    raise AssertionError(actual)


async def main() -> None:
    command = "recorder/import_statistics"
    middle = "2024-01-01T04:00:00Z"
    last = "2024-01-01T02:00:00-03:00"
    water = batch(WATER, [(START, 74, 0), (last, 77, 3)])
    async with ClientSession() as session:
        await (await connect(session, "")).close()
        member = await connect(session, "member")
        assert await call(member, command, reject=True, **water) == "unauthorized"
        await member.close()
        print("Authentication and permissions OK")
        ws = await connect(session, "admin")
        assert not any((await read(ws)).values()), "Start a fresh lab for each run"
        assert await call(ws, command, reject=True, stats=[]) == "invalid_format"
        for date in ("2024-01-01T03:30:00Z", "2024-01-01T03:00:00"):
            error = await call(ws, command, reject=True, **batch(WATER, [(date, 74, 0)]))
            assert error == "home_assistant_error", error
        a, b, c = 1704078000000, 1704081600000, 1704085200000
        await call(ws, command, **water)
        await verify(ws, {WATER: [(a, 74, 0, 0), (c, 77, 3, 3)]})
        await call(ws, command, **batch(WATER, [(middle, 76, 2)]))
        await verify(ws, {WATER: [(a, 74, 0, 0), (b, 76, 2, 2), (c, 77, 3, 1)]})
        correction = batch(WATER, [(middle, 75, 1)])
        cost = batch(COST, [(START, 0, 0), (middle, 4, 4), (last, 12, 12)])
        expected = {
            WATER: [(a, 74, 0, 0), (b, 75, 1, 1), (c, 77, 3, 2)],
            COST: [(a, 0, 0, 0), (b, 4, 4, 4), (c, 12, 12, 8)],
        }
        for _ in range(2):
            await call(ws, command, **correction)
            await call(ws, command, **cost)
            await asyncio.sleep(1)
            await verify(ws, expected)
        await verify(ws, {WATER: [(a, 77, 3, 3)], COST: [(a, 12, 12, 12)]}, "day")
        source = {"type": "water", "stat_energy_from": WATER, "stat_cost": COST}
        await call(ws, "energy/save_prefs", energy_sources=[source])
        prefs = await call(ws, "energy/get_prefs")
        assert source.items() <= prefs["energy_sources"][0].items()
        print("Energy preferences OK")
        await ws.close()


asyncio.run(main())
