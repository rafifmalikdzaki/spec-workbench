"""Allowlisted public URLs for stored evidence sources."""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit


def public_url(value):
    if not value:
        return None
    url = urlsplit(value)
    if url.scheme not in {"http", "https"} or not url.hostname:
        return None
    fragment = (
        url.fragment if re.fullmatch(r"/experiments/[0-9]+/runs/[a-f0-9]+", url.fragment) else ""
    )
    return urlunsplit((url.scheme, url.netloc.rsplit("@", 1)[-1], url.path, "", fragment))
