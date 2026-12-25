# telesaved/signin_limits.py — Slows down password and PIN guessing
#
# Architectural decisions honoured:
#   AD-6: No import of app.py. This module has no configuration of its own.
#
# Failed sign-ins are counted twice: per username and address together, and per address.
# Nothing is counted per username alone, because then anyone could lock a known user out
# by failing on purpose.

import ipaddress
import math
import time
from collections import OrderedDict, deque

WINDOW_SECONDS = 300
MAX_PER_USER_AND_ADDRESS = 10
MAX_PER_ADDRESS = 50
# Entries kept per table. Beyond this the ones that failed longest ago are dropped.
MAX_TRACKED = 5_000


class _Failures:
    __slots__ = ("times", "announced")

    def __init__(self, limit):
        self.times = deque(maxlen=limit)
        self.announced = None


class _Table:
    """Recent failures per key, ordered by latest failure, oldest first."""

    def __init__(self, limit):
        self.limit = limit
        self.entries = OrderedDict()

    def seconds_left(self, key, now):
        entry = self.entries.get(key)
        if entry is None or len(entry.times) < self.limit:
            return 0
        # times holds only the last `limit` failures, so times[0] decides when one more is allowed.
        return max(0, math.ceil(entry.times[0] + WINDOW_SECONDS - now))

    def add(self, key, now):
        """Record a failure. Returns True when it starts a lockout not yet announced in this window."""
        entry = self.entries.get(key)
        if entry is None:
            entry = self.entries[key] = _Failures(self.limit)
        entry.times.append(now)
        self.entries.move_to_end(key)
        while self.entries:
            oldest = next(iter(self.entries.values()))
            if len(self.entries) <= MAX_TRACKED and now - oldest.times[-1] < WINDOW_SECONDS:
                break
            self.entries.popitem(last=False)
        if not self.seconds_left(key, now):
            return False
        if entry.announced is not None and now - entry.announced < WINDOW_SECONDS:
            return False
        entry.announced = now
        return True


class SignInLimiter:
    """Callers must not await between retry_after() and record_failure(), or parallel
    requests could all pass the check before any of them is counted."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.by_user = _Table(MAX_PER_USER_AND_ADDRESS)
        self.by_address = _Table(MAX_PER_ADDRESS)

    def retry_after(self, username, address):
        """Seconds until this username may be tried again from this address; 0 means now."""
        now = self.clock()
        return max(self.by_user.seconds_left((username, address), now),
                   self.by_address.seconds_left(address, now))

    def record_failure(self, username, address):
        """Count a failed sign-in. Returns a description of each lockout it started, for the audit log."""
        now = self.clock()
        minutes = WINDOW_SECONDS // 60
        started = []
        if self.by_user.add((username, address), now):
            started.append(f"Sign-in as {username or '(blank)'} from {address} blocked: "
                           f"{MAX_PER_USER_AND_ADDRESS} failures in {minutes} minutes")
        if self.by_address.add(address, now):
            started.append(f"All password sign-ins from {address} blocked: "
                           f"{MAX_PER_ADDRESS} failures in {minutes} minutes")
        return started

    def record_success(self, username, address):
        """Forget this user's failures. The address keeps its count: otherwise someone with an
        account of their own could sign in now and then to keep guessing at others."""
        self.by_user.entries.pop((username, address), None)

    def clear(self):
        self.by_user.entries.clear()
        self.by_address.entries.clear()


class PinLimiter:
    """Limits guesses at the privacy PIN, per signed-in user.

    A PIN is short, so the wait doubles with each wrong one instead of starting over. Counting
    per user can't lock a stranger out, because only a signed-in user can try the PIN.
    """
    FREE_ATTEMPTS = 5
    FIRST_WAIT = 60
    LONGEST_WAIT = 3600
    FORGET_AFTER = 24 * 3600  # so that a few typos spread over months don't add up

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.entries = {}  # user -> (wrong PINs, time of the last one, locked until)

    def retry_after(self, user):
        """Seconds until this user may try the PIN again; 0 means now."""
        entry = self.entries.get(user)
        return max(0, math.ceil(entry[2] - self.clock())) if entry else 0

    def record_failure(self, user):
        """Count a wrong PIN. Returns the seconds this user is now locked out for, or 0."""
        now = self.clock()
        count, last, _ = self.entries.get(user, (0, now, 0))
        count = 1 if now - last >= self.FORGET_AFTER else count + 1
        extra = count - self.FREE_ATTEMPTS
        wait = 0 if extra < 0 else min(self.FIRST_WAIT * 2 ** min(extra, 16), self.LONGEST_WAIT)
        self.entries[user] = (count, now, now + wait)
        return wait

    def reset(self, user):
        self.entries.pop(user, None)

    def clear(self):
        self.entries.clear()


# ── Client address ────────────────────────────────────────────────────────────

def parse_trusted_proxies(value):
    """Return (networks, invalid entries) for the trusted_proxies setting."""
    if isinstance(value, str):
        value = [value]
    elif value is None:
        value = []
    elif not isinstance(value, (list, tuple)):
        return (), [str(value)]
    networks, invalid = [], []
    for item in value:
        try:
            networks.append(ipaddress.ip_network(str(item).strip(), strict=False))
        except ValueError:
            invalid.append(str(item))
    return tuple(networks), invalid


def _parse_address(text):
    try:
        address = ipaddress.ip_address(str(text or "").strip().split("%", 1)[0])
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def client_address(peer, forwarded_for, trusted_proxies):
    """The address to count sign-ins against.

    X-Forwarded-For counts only while the hop that sent it is a trusted proxy. It is read from
    the right, because each proxy adds to the end and the client can write anything before that.
    IPv6 clients are grouped by /64: one customer usually has that whole range to pick from.
    """
    address = _parse_address(peer)
    if address is None:
        return "unknown"
    hops = [hop for line in forwarded_for for hop in line.split(",")]
    while hops and any(address in network for network in trusted_proxies):
        previous = _parse_address(hops.pop())
        if previous is None:
            break
        address = previous
    if address.version == 6:
        return str(ipaddress.ip_network((int(address), 64), strict=False))
    return str(address)
