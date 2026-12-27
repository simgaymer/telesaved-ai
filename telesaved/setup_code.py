# telesaved/setup_code.py — Proof that whoever creates the first administrator controls the server
#
# Architectural decisions honoured:
#   AD-6: No import of app.py. This module has no configuration of its own.
#
# Without accounts, TeleSaved can't tell a new server from one whose data folder is missing. So
# creating the first account always needs a code that only the server's log shows.

import hmac
import re
import secrets

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without I, O, 0 and 1, which look alike
# 32 letters to the power of 10 is 50 bits, far too many to guess, so wrong codes need no lockout.
LENGTH = 10


def new_code():
    letters = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
    return f"{letters[:5]}-{letters[5:]}"


def _plain(text):
    return re.sub(r"[\s-]", "", text).upper().encode()


def matches(entered, code):
    """Whether the entered code is right. Case, spaces and hyphens don't matter."""
    return isinstance(entered, str) and hmac.compare_digest(_plain(entered), _plain(code))
