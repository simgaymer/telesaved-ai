"""The bind_host setting (telesaved/listen.py): which addresses the web interface answers on."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from aiohttp import ClientSession, web

import telesaved.listen as listen

NOT_HERE = "192.0.2.10"  # reserved for documentation, so no computer has it


@pytest.mark.parametrize("value,addresses,invalid", [
    (None, ["0.0.0.0"], []),
    ("", ["0.0.0.0"], []),
    ([], ["0.0.0.0"], []),
    ("192.0.2.1", ["192.0.2.1"], []),
    (" 192.0.2.1, 127.0.0.1 ", ["192.0.2.1", "127.0.0.1"], []),
    (["192.0.2.1", "127.0.0.1", "192.0.2.1"], ["192.0.2.1", "127.0.0.1"], []),
    (["::1", "2001:DB8::0:1"], ["::1", "2001:db8::1"], []),
    (["127.0.0.1", "0.0.0.0", "::1"], ["0.0.0.0", "::1"], []),
    (["127.0.0.1", "server.example", "192.0.2.0/24", 5], ["127.0.0.1"], ["server.example", "192.0.2.0/24", "5"]),
    # Nothing usable: no address at all, never all of them.
    ("192.0.2.300", [], ["192.0.2.300"]),
    (True, [], ["True"]),
    ([None], [], ["None"]),
])
def test_parse_bind_host(value, addresses, invalid):
    assert listen.parse_bind_host(value) == (addresses, invalid)


@pytest.fixture
def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
async def runner():
    async def hello(request):
        return web.Response(text="synthetic")
    app = web.Application()
    app.router.add_get("/", hello)
    runner = web.AppRunner(app)
    await runner.setup()
    yield runner
    await runner.cleanup()


async def answers(address, port):
    try:
        async with ClientSession() as session, session.get(f"http://{address}:{port}/") as resp:
            return await resp.text() == "synthetic"
    except OSError:
        return False


async def test_answers_only_on_the_chosen_address(runner, port):
    listener = listen.Listener("127.0.0.1", "bind_host in config.json", port)
    await listener.start(runner)
    assert await answers("127.0.0.1", port)
    assert not await answers("127.0.0.2", port)
    assert listener.status() == {"port": port, "setting": "bind_host in config.json", "active": ["127.0.0.1"],
                                 "waiting": [], "invalid": [], "all": False}


async def test_answers_on_several_addresses(runner, port):
    await listen.Listener(["127.0.0.1", "127.0.0.2"], "bind_host", port).start(runner)
    assert await answers("127.0.0.1", port) and await answers("127.0.0.2", port)


async def test_all_addresses_by_default(runner, port):
    listener = listen.Listener("", "TELESAVED_BIND_HOST", port)
    await listener.start(runner)
    assert await answers("127.0.0.1", port) and await answers("127.0.0.2", port)
    assert listener.status()["all"] is True


@pytest.mark.parametrize("value,named", [
    (NOT_HERE, f"this server doesn't have the address {NOT_HERE}"),
    ("server.example", "'server.example' isn't an IP address"),
])
async def test_no_usable_address_stops_the_start(runner, port, value, named):
    with pytest.raises(listen.ListenError) as stop:
        await listen.Listener(value, "bind_host in config.json", port).start(runner)
    assert named in str(stop.value) and "bind_host in config.json" in str(stop.value)
    assert not await answers("127.0.0.1", port)


async def test_a_port_in_use_is_named(runner):
    with socket.socket() as other:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows would share the port otherwise
            other.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        other.bind(("127.0.0.1", 0))
        other.listen()
        taken = other.getsockname()[1]
        with pytest.raises(listen.ListenError, match=f"can't use port {taken} on 127.0.0.1"):
            await listen.Listener("127.0.0.1", "bind_host", taken).start(runner)


async def test_an_address_that_comes_later_is_opened(runner, port, monkeypatch, caplog):
    """A tunnel that isn't up yet doesn't stop the other addresses."""
    present = {"127.0.0.1"}
    monkeypatch.setattr(listen, "server_has_address", lambda address: address in present)
    monkeypatch.setattr(listen.Listener, "RETRY_SECONDS", 0.02)
    listener = listen.Listener(["127.0.0.1", "127.0.0.2", "oops"], "bind_host in config.json", port)
    await listener.start(runner)
    assert "this server doesn't have the address 127.0.0.2" in caplog.text and "'oops' isn't" in caplog.text
    assert await answers("127.0.0.1", port) and not await answers("127.0.0.2", port)
    assert listener.status()["waiting"] == ["127.0.0.2"] and listener.status()["invalid"] == ["oops"]
    present.add("127.0.0.2")
    await asyncio.wait_for(listener._retry_task, 5)
    assert await answers("127.0.0.2", port)
    assert listener.status()["waiting"] == []


# ── The service itself ────────────────────────────────────────────────────────

@pytest.fixture
def start_service(tmp_path):
    """Run a copy of app.py as the service does, with the AI libraries stubbed."""
    repo = Path(listen.__file__).parent.parent
    shutil.copy(repo / "app.py", tmp_path)
    shutil.copytree(repo / "telesaved", tmp_path / "telesaved", ignore=shutil.ignore_patterns("__pycache__"))
    code = """
import runpy, sys
from unittest.mock import MagicMock
for name in ("clip", "faiss", "torch", "PIL", "PIL.Image", "ultralytics"):
    sys.modules[name] = MagicMock()
sys.modules["clip"].load.return_value = (MagicMock(), MagicMock())
sys.path.insert(0, ".")
runpy.run_path("app.py", run_name="__main__")
"""

    def _start(config, bind_env=""):
        (tmp_path / "config.json").write_text(config)
        env = {**os.environ, "TELESAVED_BIND_HOST": bind_env, "TELESAVED_BASE_PATH": str(tmp_path / "library")}
        return subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=60)
    _start.config = {"api_id": 0, "api_hash": "", "base_path": str(tmp_path / "library")}
    _start.log = tmp_path / "library" / "telesaved.log"
    return _start


@pytest.mark.parametrize("extra,bind_env,setting", [
    ({"bind_host": NOT_HERE}, "127.0.0.1", "bind_host in config.json"),  # config.json comes first
    ({}, NOT_HERE, "TELESAVED_BIND_HOST"),
])
def test_service_names_an_address_it_does_not_have(start_service, extra, bind_env, setting):
    result = start_service(json.dumps({**start_service.config, **extra}), bind_env)
    assert result.returncode == 1  # systemd starts it again
    log = start_service.log.read_text()
    assert f"Check {setting}: this server doesn't have the address {NOT_HERE}" in log
    assert "Traceback" not in log + result.stderr


def test_a_typing_mistake_in_config_json_does_not_open_every_address(start_service):
    result = start_service('{"bind_host": ["127.0.0.1",], "api_id": 0}')
    assert result.returncode == 1
    assert "sets bind_host but can't be read" in result.stderr and "Traceback" not in result.stderr


# ── Administration → System ───────────────────────────────────────────────────

async def test_system_page_gets_the_addresses(client, make_user, headers, app_module, monkeypatch):
    listener = listen.Listener("", "TELESAVED_BIND_HOST", 8080)
    listener.active = ["0.0.0.0"]
    monkeypatch.setattr(app_module, "LISTENER", listener)
    body = await (await client.get("/api/admin/system", headers=headers(make_user("Admin")))).json()
    assert body["listening"]["all"] is True and body["listening"]["active"] == ["0.0.0.0"]
    assert body["listening"]["this_address"] == "127.0.0.1"
