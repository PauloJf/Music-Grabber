"""Two-step sign-in codes: TOTP (RFC 6238, what Bitwarden and the other authenticators use) and recovery codes.

Stdlib only, no storage and no network: ``Ops`` keeps the secret, the last step used and the hashes of the
recovery codes (``db/users.py``).
"""

import base64
import hashlib
import hmac
import re
import secrets
import time
from typing import Optional
from urllib.parse import quote, urlencode

ISSUER = "Music Grabber"
DIGITS, PERIOD = 6, 30               # SHA-1, 6 digits, 30 s: what every authenticator assumes
DRIFT = 1                            # steps accepted either side, for a clock that is a little off
RECOVERY_CODES = 10
# No 0/o, 1/l/i: a recovery code is read off paper.
_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"


def new_secret() -> str:
    """160 random bits in base32, the form authenticators take typed in."""
    return base64.b32encode(secrets.token_bytes(20)).decode()


def uri(secret: str, username: str) -> str:
    """The ``otpauth://`` address a QR code holds."""
    query = urlencode({"secret": secret, "issuer": ISSUER, "algorithm": "SHA1", "digits": DIGITS, "period": PERIOD}, quote_via=quote)
    return f"otpauth://totp/{quote(f'{ISSUER}:{username}')}?{query}"


def code_at(secret: str, step: int) -> str:
    mac = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    at = mac[-1] & 15
    return str((int.from_bytes(mac[at:at + 4], "big") & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def matching_step(secret: str, code, after: int = -1, now: Optional[float] = None) -> Optional[int]:
    """The time step ``code`` is good for, or None. Steps up to ``after`` were used already and don't count."""
    typed = re.sub(r"[\s-]", "", code) if isinstance(code, str) and len(code) <= 32 else ""
    if not re.fullmatch(r"[0-9]{%d}" % DIGITS, typed):
        return None
    step, found = int((time.time() if now is None else now) // PERIOD), None
    for s in range(step - DRIFT, step + DRIFT + 1):          # always all of them: the time taken tells nothing
        if hmac.compare_digest(code_at(secret, s), typed) and s > after and found is None:
            found = s
    return found


def new_recovery_codes() -> list[str]:
    """Ten one-use codes of 49 random bits each, for a lost phone."""
    def part() -> str:
        return "".join(secrets.choice(_ALPHABET) for _ in range(5))
    return [f"{part()}-{part()}" for _ in range(RECOVERY_CODES)]


def recovery_hash(code) -> str:
    """What is stored of a recovery code; "" for something that can't be one. They are random, not chosen, so a
    plain hash is enough."""
    typed = re.sub(r"[\s-]", "", code).lower() if isinstance(code, str) and len(code) <= 32 else ""
    return hashlib.sha256(typed.encode()).hexdigest() if len(typed) == 10 and set(typed) <= set(_ALPHABET) else ""
