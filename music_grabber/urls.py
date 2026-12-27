"""Which machine an address really names.

``urlsplit`` and requests do not read every address alike: ``http://10.0.0.1\\@example.org/`` is example.org to one
and 10.0.0.1 to the other. So a check on where an address leads is only worth something on the address requests has
settled on, and that same address must be the one that is asked."""

from urllib.parse import urlsplit

import requests


def real_url(url: str) -> str:
    """The address requests would ask for ``url``. Raises a RequestException when it is not one."""
    return requests.Request("GET", url).prepare().url


def server_key(url: str):
    """(host, port, path) of a server address, or None when it is not one. Scheme and case do not count."""
    try:
        p = urlsplit(real_url((url or "").strip()))
        if p.scheme not in ("http", "https") or not p.hostname or "@" in p.netloc:
            return None
        return p.hostname.lower(), p.port or (443 if p.scheme == "https" else 80), p.path.rstrip("/")
    except (requests.RequestException, ValueError):
        return None
