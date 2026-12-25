"""Resetting the scoring gives back the shipped values, also before the first restart.

The first start, without a settings.json, is a new Python process: conftest.py gives it its own
empty data folder. Synthetic data only."""

import json
import os
import subprocess
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))

FIRST_START = """
import asyncio, json, sys
sys.path.insert(0, sys.argv[1])
import conftest
from aiohttp.test_utils import TestClient, TestServer

async def main():
    user = conftest._auth.create_local_user("admin1", "correct-horse-1", groups=["Admin"])
    token, _ = conftest._auth.create_auth_session(user["id"])
    headers = conftest.auth_headers(token)
    async with TestClient(TestServer(conftest.build_web_app(conftest._app))) as client:
        async def call(method, path, payload=None):
            resp = await client.request(method, path, json=payload, headers=headers)
            assert resp.status == 200, await resp.text()
            return await resp.json()

        seen = {"shipped": await call("GET", "/api/admin/scoring")}
        await call("POST", "/api/admin/scoring", {"weights": {"Male": 2.5}, "thresholds": {"Male": 0.9}})
        seen["changed"] = await call("GET", "/api/admin/scoring")
        await call("POST", "/api/admin/scoring/reset")
        seen["reset"] = await call("GET", "/api/admin/scoring")
    print("SEEN" + json.dumps(seen))

asyncio.run(main())
"""


def test_reset_restores_the_shipped_scoring_before_the_first_restart():
    done = subprocess.run([sys.executable, "-c", FIRST_START, TESTS_DIR],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    line = next(line for line in done.stdout.splitlines() if line.startswith("SEEN"))
    seen = json.loads(line[len("SEEN"):])

    assert seen["changed"]["weights"]["Male"] == 2.5
    assert seen["changed"]["thresholds"]["Male"] == 0.9
    assert seen["reset"]["weights"] == seen["shipped"]["weights"]
    assert seen["reset"]["thresholds"] == seen["shipped"]["thresholds"]
