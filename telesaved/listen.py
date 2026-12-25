# telesaved/listen.py — Which network addresses the web interface answers on
"""The bind_host setting: opens the web interface on the chosen addresses only.

A mistake in the setting never opens more addresses than it names. Without one usable address the
service stops, and systemd starts it again.
"""

import asyncio
import ipaddress
import logging
import socket

from aiohttp import web

logger = logging.getLogger("telesaved.listen")

ALL_ADDRESSES = "0.0.0.0"


class ListenError(Exception):
    """The web interface can't be opened on any address. The message says what to correct."""


def parse_bind_host(value):
    """Return (addresses, invalid entries) for bind_host: one address, several with commas, or a list.

    Not set or empty means all IPv4 addresses, as before the setting existed.
    """
    if value is None:
        value = []
    entries = []
    for item in value if isinstance(value, list) else [value]:
        entries += [part.strip() for part in item.split(",")] if isinstance(item, str) else [item]
    entries = [entry for entry in entries if entry != ""]
    if not entries:
        return [ALL_ADDRESSES], []
    addresses, invalid = [], []
    for entry in entries:
        try:
            if not isinstance(entry, str):
                raise ValueError
            address = ipaddress.ip_address(entry)
        except ValueError:
            invalid.append(str(entry))
            continue
        if str(address) not in addresses:
            addresses.append(str(address))
    # "All addresses" already includes the others of its kind; opening both would fail.
    everywhere = {ipaddress.ip_address(a).version for a in addresses if ipaddress.ip_address(a).is_unspecified}
    addresses = [a for a in addresses if ipaddress.ip_address(a).is_unspecified
                 or ipaddress.ip_address(a).version not in everywhere]
    return addresses, invalid


def server_has_address(address):
    """Whether this server has the address right now, whatever uses its ports."""
    try:
        with socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((address, 0))
        return True
    except OSError:
        return False


class Listener:
    """Opens the web interface on each address, and keeps trying the ones that aren't there yet."""

    RETRY_SECONDS = 30

    def __init__(self, value, setting, port):
        self.setting, self.port = setting, port
        self.addresses, self.invalid = parse_bind_host(value)
        self.active = []
        self._retry_task = None

    @property
    def waiting(self):
        return [a for a in self.addresses if a not in self.active]

    async def _open(self, runner, address):
        """Open one address. Returns "" or the reason why it can't be opened."""
        if not server_has_address(address):
            return f"this server doesn't have the address {address}"
        site = web.TCPSite(runner, address, self.port)
        try:
            await site.start()
        except OSError as e:
            await site.stop()
            return f"can't use port {self.port} on {address}; another program may be using it ({e})"
        self.active.append(address)
        logger.info("Web interface listening on %s, port %s", address, self.port)
        return ""

    async def start(self, runner):
        """Open every address that can be opened. Raises ListenError if there is none."""
        problems = [f"{entry!r} isn't an IP address" for entry in self.invalid]
        for address in self.addresses:
            problem = await self._open(runner, address)
            if problem:
                problems.append(problem)
        if not self.active:
            raise ListenError(f"The web interface can't start. Check {self.setting}: {'; '.join(problems)}. "
                              "\"ip -brief address\" lists this server's addresses.")
        for problem in problems:
            logger.error("Check %s: %s", self.setting, problem)
        if self.waiting:
            logger.error("Trying again every %s seconds: %s", self.RETRY_SECONDS, ", ".join(self.waiting))
            self._retry_task = asyncio.create_task(self._keep_trying(runner))

    async def _keep_trying(self, runner):
        while self.waiting:
            await asyncio.sleep(self.RETRY_SECONDS)
            for address in self.waiting:
                await self._open(runner, address)

    def status(self):
        return {"port": self.port, "setting": self.setting, "active": list(self.active),
                "waiting": self.waiting, "invalid": list(self.invalid),
                "all": any(ipaddress.ip_address(a).is_unspecified for a in self.active)}
