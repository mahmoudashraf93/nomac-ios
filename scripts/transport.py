"""Bounded NoMac HTTPS requests. Never forward account credentials on redirects."""
import json
import os
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(method, path, body=None, *, operation=False, api="simulator"):
    if api != "simulator" and (api, method, path) != ("mac", "GET", "credits"):
        raise ValueError("Only simulator operations and read-only credits supported")
    token = os.environ.get("NOMAC_API_KEY")
    if not token:
        raise RuntimeError("Missing NOMAC_API_KEY HTTP secret for nomac.app")
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    if operation:
        headers["Idempotency-Key"] = str(uuid.uuid4())
    if isinstance(body, bytes):
        headers["Content-Type"] = "application/gzip"
        data = body
    else:
        data = json.dumps(body).encode() if body is not None else None
    req = Request(f"https://nomac.app/api/v1/{api}/" + path, data, headers, method=method)
    retries = 3 if operation or method in ("GET", "DELETE") else 0
    for attempt in range(retries + 1):
        delay = 2 ** (attempt + 1)
        try:
            with build_opener(NoRedirect).open(req, timeout=50) as response:
                if method == "PUT":
                    response.read()
                    return {}
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 429 and api == "simulator":
                seconds = exc.headers.get("Retry-After", "")
                delay = int(seconds) if seconds.isdigit() else max(5, delay)
            elif exc.code not in (502, 503, 504):
                raise RuntimeError(f"NoMac {method} {path}: HTTP {exc.code}") from None
            if attempt == retries or delay > 60:
                raise RuntimeError(f"NoMac {method} {path}: HTTP {exc.code}") from None
        except (URLError, TimeoutError, ConnectionError):
            if attempt == retries:
                raise RuntimeError(f"NoMac {method} {path}: network failure") from None
        time.sleep(delay)


def credits():
    seconds = int(request("GET", "credits", api="mac")["credits"]["spendable_seconds"])
    print(f"Available NoMac time: {seconds} seconds", flush=True)
    return seconds


def put_archive(url, data, allowed_host):
    """Large file uploads use the provider's signed URL, with no bearer header."""
    parts = urlsplit(url)
    if (not allowed_host or parts.scheme != "https" or parts.hostname != allowed_host
            or parts.username or parts.password or parts.port not in (None, 443)):
        raise ValueError("Signed storage host differs from the approved host. Stop this phone.")
    req = Request(url, data=data, headers={"Content-Length": str(len(data))}, method="PUT")
    try:
        with build_opener(NoRedirect).open(req, timeout=120) as response:
            response.read()
    except (URLError, TimeoutError, ConnectionError):
        raise RuntimeError("Storage upload failed. Check the exact provider host and Cloud network policy.") from None
