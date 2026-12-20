"""S3-compatible content-addressed object storage.

The store speaks the same protocol as :class:`FilesystemObjectStore` and uses
the same key layout, ``<prefix><digest[:2]>/<digest>``. It uses only the
standard library. Requests are signed with AWS Signature Version 4 and go
through :mod:`urllib.request`.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException

from .object_store import (
    ObjectCorrupted,
    ObjectNotFound,
    ObjectStoreError,
    digest_bytes,
    valid_digest,
)

__all__ = ["MissingCredentialsError", "S3ObjectStore", "S3ObjectStoreError"]

_DEFAULT_REGION = "us-east-1"
_DEFAULT_PREFIX = "objects/sha256/"
_BACKOFF = (0.1, 0.3)
_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")


class S3ObjectStoreError(ObjectStoreError):
    """An S3 operation failed, carrying the HTTP ``status`` when one exists."""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


class MissingCredentialsError(S3ObjectStoreError):
    """No S3 credentials were available when a request was first made."""


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _signing_key(
    secret_access_key: str, date_stamp: str, region: str, service: str = "s3"
) -> bytes:
    k_date = _hmac_sha256(f"AWS4{secret_access_key}".encode(), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _credential_scope(date_stamp: str, region: str, service: str = "s3") -> str:
    return f"{date_stamp}/{region}/{service}/aws4_request"


def _canonical_headers(headers: dict[str, str]) -> str:
    return "".join(f"{name}:{headers[name].strip()}\n" for name in sorted(headers))


def _canonical_query(params: list[tuple[str, str]]) -> str:
    encoded = sorted(
        (urllib.parse.quote(name, safe=""), urllib.parse.quote(value, safe=""))
        for name, value in params
    )
    return "&".join(f"{name}={value}" for name, value in encoded)


def _canonical_request(
    method: str,
    canonical_uri: str,
    canonical_query: str,
    headers: dict[str, str],
    signed_headers: list[str],
    payload_hash: str,
) -> str:
    header_items = headers.items() if isinstance(headers, dict) else headers
    lowered = {name.lower(): value for name, value in header_items}
    if isinstance(signed_headers, str):
        ordered = sorted(name for name in signed_headers.split(";") if name)
    else:
        ordered = sorted(name.lower() for name in signed_headers)
    return (
        f"{method.upper()}\n"
        f"{canonical_uri}\n"
        f"{canonical_query}\n"
        f"{_canonical_headers(lowered)}\n"
        f"{';'.join(ordered)}\n"
        f"{payload_hash}"
    )


def _string_to_sign(amz_date: str, scope: str, canonical_request: str) -> str:
    digest = _sha256_hex(canonical_request.encode())
    return f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{digest}"


def _authorization_header(
    access_key_id: str, scope: str, signed_headers: list[str], signature: str
) -> str:
    ordered = ";".join(sorted(name.lower() for name in signed_headers))
    return (
        f"AWS4-HMAC-SHA256 Credential={access_key_id}/{scope}, "
        f"SignedHeaders={ordered}, Signature={signature}"
    )


class S3ObjectStore:
    """Objects in an S3-compatible bucket, addressed by SHA-256 digest.

    Credentials and endpoint settings fall back to the ``AWS_ACCESS_KEY_ID``,
    ``AWS_SECRET_ACCESS_KEY``, ``AWS_SESSION_TOKEN``, ``AWS_REGION`` or
    ``AWS_DEFAULT_REGION``, and ``AWS_ENDPOINT_URL`` environment variables.
    They are read when a request is made, so missing credentials raise
    :class:`MissingCredentialsError` at first use rather than at import or
    construction time. ``region`` resolves from the environment when not
    given explicitly, and otherwise defaults to ``us-east-1``.
    """

    _signing_key = staticmethod(_signing_key)
    _canonical_request = staticmethod(_canonical_request)
    _hmac_sha256 = staticmethod(_hmac_sha256)
    _sha256_hex = staticmethod(_sha256_hex)
    _credential_scope = staticmethod(_credential_scope)
    _string_to_sign = staticmethod(_string_to_sign)

    def __init__(
        self,
        bucket: str,
        *,
        region: str | None = None,
        endpoint_url: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        session_token: str | None = None,
        prefix: str = _DEFAULT_PREFIX,
        timeout: float = 30.0,
        sleep: Callable[[float], None] | None = None,
        sleep_function: Callable[[float], None] | None = None,
        max_attempts: int = 3,
    ):
        if not bucket:
            raise ValueError("bucket must not be empty")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self.bucket = bucket
        self._region = region
        self._endpoint_url = endpoint_url
        self._access_key_id = access_key_id
        self._secret_access_key = secret_access_key
        self._session_token = session_token
        self.prefix = self._normalize_prefix(prefix)
        self.timeout = float(timeout)
        self.max_attempts = int(max_attempts)
        resolved_sleep = sleep_function or sleep or (lambda seconds: time.sleep(seconds))
        self._sleep = resolved_sleep
        self.sleep = resolved_sleep
        self.sleep_function = resolved_sleep

    def __repr__(self) -> str:
        return (
            f"S3ObjectStore(bucket={self.bucket!r}, region={self.region!r}, "
            f"endpoint_url={self.endpoint_url!r}, prefix={self.prefix!r})"
        )

    @staticmethod
    def _normalize_prefix(prefix: str) -> str:
        if not prefix:
            return ""
        return prefix if prefix.endswith("/") else f"{prefix}/"

    @property
    def region(self) -> str:
        return (
            self._region
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or _DEFAULT_REGION
        )

    @region.setter
    def region(self, value: str | None) -> None:
        self._region = value

    @property
    def endpoint_url(self) -> str | None:
        return self._endpoint_url or os.environ.get("AWS_ENDPOINT_URL") or None

    @endpoint_url.setter
    def endpoint_url(self, value: str | None) -> None:
        self._endpoint_url = value

    @property
    def access_key_id(self) -> str | None:
        return self._access_key_id or os.environ.get("AWS_ACCESS_KEY_ID") or None

    @access_key_id.setter
    def access_key_id(self, value: str | None) -> None:
        self._access_key_id = value

    @property
    def secret_access_key(self) -> str | None:
        return self._secret_access_key or os.environ.get("AWS_SECRET_ACCESS_KEY") or None

    @secret_access_key.setter
    def secret_access_key(self, value: str | None) -> None:
        self._secret_access_key = value

    @property
    def session_token(self) -> str | None:
        return self._session_token or os.environ.get("AWS_SESSION_TOKEN") or None

    @session_token.setter
    def session_token(self, value: str | None) -> None:
        self._session_token = value

    def _credentials(self) -> tuple[str, str, str | None]:
        access_key_id = self.access_key_id
        secret_access_key = self.secret_access_key
        if not access_key_id or not secret_access_key:
            raise MissingCredentialsError(
                "S3 credentials are missing: pass access_key_id and "
                "secret_access_key or set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY"
            )
        return access_key_id, secret_access_key, self.session_token

    def key_for_digest(self, digest: str) -> str:
        digest = valid_digest(digest)
        return f"{self.prefix}{digest[:2]}/{digest}"

    _key_for_digest = key_for_digest
    path_for = key_for_digest

    def put(self, data: bytes) -> str:
        data = bytes(data)
        digest = digest_bytes(data)
        if self.exists(digest):
            return digest
        self._put_object(digest, data)
        return digest

    def put_if_absent(self, data: bytes) -> str:
        data = bytes(data)
        digest = digest_bytes(data)
        if self.exists(digest):
            return digest
        self._put_object(digest, data, conditional=True)
        return digest

    def get(self, digest: str) -> bytes:
        digest = valid_digest(digest)
        status, _, body = self._request("GET", self._object_url(self._key_for_digest(digest)))
        if status == 404:
            raise ObjectNotFound(f"No object {digest}")
        if not 200 <= status < 300:
            raise S3ObjectStoreError(
                f"S3 GET object {digest} failed with status {status}", status=status
            )
        if digest_bytes(body) != digest:
            raise ObjectCorrupted(f"Object {digest} does not match its content address")
        return body

    def exists(self, digest: str) -> bool:
        digest = valid_digest(digest)
        status, _, _ = self._request("HEAD", self._object_url(self._key_for_digest(digest)))
        if status == 200:
            return True
        if status == 404:
            return False
        raise S3ObjectStoreError(
            f"S3 HEAD object {digest} failed with status {status}", status=status
        )

    def iter_digests(self) -> Iterator[str]:
        """Yield every digest under the prefix, paginating LIST responses."""
        continuation: str | None = None
        while True:
            params: list[tuple[str, str]] = [("list-type", "2"), ("prefix", self.prefix)]
            if continuation:
                params.append(("continuation-token", continuation))
            status, _, body = self._request("GET", self._bucket_url(params))
            if not 200 <= status < 300:
                raise S3ObjectStoreError(f"S3 LIST failed with status {status}", status=status)
            try:
                root = ET.fromstring(body)
            except ET.ParseError as exc:
                raise ObjectStoreError("S3 LIST returned malformed XML") from exc
            truncated = False
            next_token: str | None = None
            for element in root.iter():
                name = element.tag.rsplit("}", 1)[-1]
                if name == "Contents":
                    for child in element:
                        if child.tag.rsplit("}", 1)[-1] == "Key" and child.text:
                            candidate = child.text.rsplit("/", 1)[-1]
                            if _DIGEST_RE.fullmatch(candidate):
                                yield candidate
                elif name == "IsTruncated" and element.text:
                    truncated = element.text.strip().lower() == "true"
                elif name == "NextContinuationToken" and element.text:
                    next_token = element.text
            if not truncated:
                return
            if not next_token:
                raise ObjectStoreError("S3 LIST was truncated without a continuation token")
            continuation = next_token

    def delete(self, digest: str) -> bool:
        """Delete the object, returning False when the server reports it absent."""
        digest = valid_digest(digest)
        status, _, _ = self._request("DELETE", self._object_url(self._key_for_digest(digest)))
        if status in (200, 204):
            return True
        if status == 404:
            return False
        raise S3ObjectStoreError(
            f"S3 DELETE object {digest} failed with status {status}", status=status
        )

    def modified_at(self, digest: str) -> datetime | None:
        """Return the object Last-Modified time in UTC, or None when it is absent."""
        digest = valid_digest(digest)
        status, headers, _ = self._request("HEAD", self._object_url(self._key_for_digest(digest)))
        if status == 404:
            return None
        if not 200 <= status < 300:
            raise S3ObjectStoreError(
                f"S3 HEAD object {digest} failed with status {status}", status=status
            )
        last_modified = headers.get("last-modified")
        if not last_modified:
            raise S3ObjectStoreError(
                f"S3 HEAD object {digest} returned no Last-Modified header", status=status
            )
        try:
            modified = parsedate_to_datetime(last_modified)
        except (TypeError, ValueError) as exc:
            raise S3ObjectStoreError(
                f"S3 HEAD object {digest} returned an invalid Last-Modified header",
                status=status,
            ) from exc
        if modified.tzinfo is None:
            modified = modified.replace(tzinfo=UTC)
        return modified.astimezone(UTC)

    def _put_object(self, digest: str, data: bytes, *, conditional: bool = False) -> int:
        headers = {
            "Content-Type": "application/octet-stream",
            "x-amz-meta-sha256": digest,
        }
        if conditional:
            headers["If-None-Match"] = "*"
        status, _, _ = self._request(
            "PUT", self._object_url(self._key_for_digest(digest)), body=data, headers=headers
        )
        if 200 <= status < 300 or (conditional and status == 412):
            return status
        raise S3ObjectStoreError(
            f"S3 PUT object {digest} failed with status {status}", status=status
        )

    def _parsed_endpoint(self) -> tuple[str, str, str]:
        raw = (self.endpoint_url or "").strip()
        if "://" not in raw:
            raw = f"https://{raw}"
        parsed = urllib.parse.urlparse(raw)
        return parsed.scheme or "https", parsed.netloc, parsed.path.rstrip("/")

    @staticmethod
    def _is_amazon_host(host: str) -> bool:
        return host == "amazonaws.com" or host.endswith(".amazonaws.com")

    def _virtual_host(self, host: str) -> str:
        hostname = host
        port = ""
        if ":" in host:
            maybe_host, maybe_port = host.rsplit(":", 1)
            if maybe_port.isdigit():
                hostname = maybe_host
                port = f":{maybe_port}"
        if hostname in ("s3.amazonaws.com", "amazonaws.com"):
            return f"{self.bucket}.s3.amazonaws.com{port}"
        return f"{self.bucket}.{hostname}{port}"

    def _object_url(self, key: str, query: list[tuple[str, str]] | None = None) -> str:
        return self._build_url(key, query=query)

    def _bucket_url(self, query: list[tuple[str, str]] | None = None) -> str:
        return self._build_url(None, query=query)

    def _build_url(self, key: str | None, *, query: list[tuple[str, str]] | None = None) -> str:
        quoted_key = urllib.parse.quote(key, safe="/~") if key else ""
        if self.endpoint_url:
            scheme, netloc, base_path = self._parsed_endpoint()
            hostname = netloc
            if ":" in netloc and netloc.rsplit(":", 1)[-1].isdigit():
                hostname = netloc.rsplit(":", 1)[0]
            if self._is_amazon_host(hostname):
                host = self._virtual_host(netloc)
                path = f"/{quoted_key}" if quoted_key else "/"
            else:
                host = netloc
                bucket_part = urllib.parse.quote(self.bucket, safe="")
                path = f"{base_path}/{bucket_part}"
                if quoted_key:
                    path = f"{path}/{quoted_key}"
        else:
            scheme = "https"
            host = f"{self.bucket}.s3.{self.region}.amazonaws.com"
            path = f"/{quoted_key}" if quoted_key else "/"
        url = f"{scheme}://{host}{path}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(sorted(query), quote_via=urllib.parse.quote)}"
        return url

    def _signed_headers_for(
        self, url: str, payload_hash: str, amz_date: str, session_token: str | None
    ) -> dict[str, str]:
        parsed = urllib.parse.urlparse(url)
        headers = {
            "host": parsed.netloc,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        if session_token:
            headers["x-amz-security-token"] = session_token
        return headers

    def _request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        last_error: Exception | None = None
        for attempt in range(self.max_attempts):
            try:
                return self._request_once(method, url, body=body, headers=headers)
            except _RetryableStatus as exc:
                last_error = exc
                if attempt >= self.max_attempts - 1:
                    raise S3ObjectStoreError(
                        f"S3 {method} {self._safe_url(url)} failed with status {exc.status}",
                        status=exc.status,
                    ) from exc
                self._sleep(_BACKOFF[min(attempt, len(_BACKOFF) - 1)])
            except (
                urllib.error.URLError,
                TimeoutError,
                ConnectionError,
                OSError,
                HTTPException,
            ) as exc:
                last_error = exc
                if attempt >= self.max_attempts - 1:
                    raise S3ObjectStoreError(
                        f"S3 {method} {self._safe_url(url)} failed: {exc}"
                    ) from exc
                self._sleep(_BACKOFF[min(attempt, len(_BACKOFF) - 1)])
        raise S3ObjectStoreError(f"S3 {method} {self._safe_url(url)} failed: {last_error}")

    @staticmethod
    def _safe_url(url: str) -> str:
        parsed = urllib.parse.urlparse(url)
        return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))

    def _request_once(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        access_key_id, secret_access_key, session_token = self._credentials()
        payload = body if body is not None else b""
        payload_hash = _sha256_hex(payload)
        now = datetime.now(UTC)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        signed = self._signed_headers_for(url, payload_hash, amz_date, session_token)
        signed_names = sorted(signed)
        parsed = urllib.parse.urlparse(url)
        canonical_uri = urllib.parse.quote(parsed.path or "/", safe="/~")
        query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        canonical_query = _canonical_query(query_pairs)
        canonical = _canonical_request(
            method, canonical_uri, canonical_query, signed, signed_names, payload_hash
        )
        scope = _credential_scope(date_stamp, self.region)
        to_sign = _string_to_sign(amz_date, scope, canonical)
        signature = hmac.new(
            _signing_key(secret_access_key, date_stamp, self.region),
            to_sign.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        request_headers: dict[str, str] = {}
        if headers:
            request_headers.update(headers)
        request_headers["x-amz-content-sha256"] = payload_hash
        request_headers["x-amz-date"] = amz_date
        if session_token:
            request_headers["x-amz-security-token"] = session_token
        request_headers["Authorization"] = _authorization_header(
            access_key_id, scope, signed_names, signature
        )
        request_body = payload if method.upper() in ("PUT", "POST", "PATCH") else None
        if method.upper() in ("PUT", "POST", "PATCH") and body is None:
            request_body = b""
        request = urllib.request.Request(
            url, data=request_body, headers=request_headers, method=method.upper()
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = response.status
                response_headers = {name.lower(): value for name, value in response.headers.items()}
                data = response.read() if method.upper() != "HEAD" else b""
                return status, response_headers, data
        except urllib.error.HTTPError as exc:
            status = exc.code
            body_bytes = b""
            try:
                body_bytes = exc.read() if method.upper() != "HEAD" else b""
            except Exception:
                body_bytes = b""
            response_headers = (
                {name.lower(): value for name, value in exc.headers.items()} if exc.headers else {}
            )
            try:
                exc.close()
            except Exception:
                pass
            if 500 <= status < 600:
                raise _RetryableStatus(status) from exc
            return status, response_headers, body_bytes


class _RetryableStatus(Exception):
    def __init__(self, status: int):
        super().__init__(f"retryable status {status}")
        self.status = status
