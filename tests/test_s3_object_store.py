"""S3 object store contract, exercised against an in-process HTTP stub."""

import hashlib
import threading
import xml.sax.saxutils as saxutils
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import pytest

from spec_workbench.storage.object_store import (
    InvalidDigest,
    ObjectCorrupted,
    ObjectNotFound,
    ObjectStore,
    ObjectStoreError,
    digest_bytes,
)
from spec_workbench.storage.s3_object_store import (
    MissingCredentialsError,
    S3ObjectStore,
    _canonical_request,
    _signing_key,
)

_AWS_ENV = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_REGION",
    "AWS_DEFAULT_REGION",
    "AWS_ENDPOINT_URL",
)


class _StubHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("HEAD")

    def do_PUT(self):
        self._handle("PUT")

    def _send(self, status, body=b"", content_type="application/octet-stream", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _handle(self, method):
        server = self.server
        parsed = urlparse(self.path)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        key = "/".join(parts[1:]) if len(parts) > 1 else ""
        query = parse_qs(parsed.query)
        headers = {name.lower(): value for name, value in self.headers.items()}
        body = b""
        if method == "PUT":
            length = int(headers.get("content-length") or 0)
            body = self.rfile.read(length) if length else b""
        server.requests.append(
            {"method": method, "path": self.path, "headers": headers, "body": body}
        )
        if method == "PUT":
            self._put(key, headers, body)
        elif method == "GET" and not key and "list-type" in query:
            self._list(query)
        elif method == "GET":
            self._get(key)
        elif method == "HEAD":
            self._head(key)
        else:
            self._send(405, b"method not allowed")

    def _put(self, key, headers, body):
        server = self.server
        if server.fail_puts > 0:
            server.fail_puts -= 1
            self._send(500, b"boom", content_type="text/plain")
            return
        if headers.get("if-none-match") == "*":
            if key in server.objects:
                self._send(412, b"precondition failed", content_type="text/plain")
                return
            if server.simulate_race:
                server.simulate_race = False
                server.objects[key] = body
                self._send(412, b"precondition failed", content_type="text/plain")
                return
        server.objects[key] = body
        self._send(200, b"", extra={"ETag": '"stub-etag"'})

    def _get(self, key):
        server = self.server
        if key not in server.objects:
            self._send(
                404, b"<Error><Code>NoSuchKey</Code></Error>", content_type="application/xml"
            )
            return
        body = b"tampered" if key in server.tamper else server.objects[key]
        self._send(200, body, extra={"ETag": '"stub-etag"'})

    def _head(self, key):
        server = self.server
        if key not in server.objects:
            self._send(404, b"")
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(server.objects[key])))
        self.send_header("ETag", '"stub-etag"')
        self.end_headers()

    def _list(self, query):
        server = self.server
        prefix = query.get("prefix", [""])[0]
        try:
            max_keys = int(query.get("max-keys", [server.page_size])[0])
        except (TypeError, ValueError):
            max_keys = server.page_size
        try:
            start = int(query.get("continuation-token", ["0"])[0])
        except (TypeError, ValueError):
            start = 0
        keys = sorted(key for key in server.objects if key.startswith(prefix))
        page = keys[start : start + max_keys]
        truncated = start + max_keys < len(keys)
        pieces = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-15/">',
            "<Name>test-bucket</Name>",
            f"<Prefix>{saxutils.escape(prefix)}</Prefix>",
            f"<KeyCount>{len(page)}</KeyCount>",
            f"<MaxKeys>{max_keys}</MaxKeys>",
            f"<IsTruncated>{str(truncated).lower()}</IsTruncated>",
        ]
        for key in page:
            pieces.append(f"<Contents><Key>{saxutils.escape(key)}</Key></Contents>")
        if truncated:
            pieces.append(f"<NextContinuationToken>{start + max_keys}</NextContinuationToken>")
        pieces.append("</ListBucketResult>")
        self._send(200, "".join(pieces).encode(), content_type="application/xml")


@pytest.fixture
def stub():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
    server.objects = {}
    server.requests = []
    server.fail_puts = 0
    server.simulate_race = False
    server.tamper = set()
    server.page_size = 2
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    endpoint = f"http://127.0.0.1:{server.server_address[1]}"
    yield server, endpoint
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.fixture
def sleeps():
    return []


def _make_store(endpoint, sleeps, **overrides):
    options = {
        "region": "us-east-1",
        "endpoint_url": endpoint,
        "access_key_id": "test-access",
        "secret_access_key": "test-secret",
        "sleep": sleeps.append,
    }
    options.update(overrides)
    return S3ObjectStore("test-bucket", **options)


@pytest.fixture
def store(stub, sleeps, monkeypatch):
    for name in _AWS_ENV:
        monkeypatch.delenv(name, raising=False)
    return _make_store(stub[1], sleeps)


def _requests(stub, method):
    return [request for request in stub.requests if request["method"] == method]


def test_put_get_round_trip_uses_the_filesystem_key_layout(store, stub):
    server, _ = stub
    data = b"board revision 1\n"
    digest = store.put(data)
    assert digest == hashlib.sha256(data).hexdigest()
    assert digest == digest_bytes(data)
    assert store.get(digest) == data
    assert store.exists(digest)
    assert store.key_for_digest(digest) == f"objects/sha256/{digest[:2]}/{digest}"
    assert set(server.objects) == {store.key_for_digest(digest)}
    put = _requests(server, "PUT")[-1]
    assert put["headers"]["content-type"] == "application/octet-stream"
    assert put["headers"]["x-amz-meta-sha256"] == digest


def test_an_empty_object_round_trips(store):
    digest = store.put(b"")
    assert store.get(digest) == b""


def test_put_short_circuits_when_the_object_already_exists(store, stub):
    server, _ = stub
    digest = store.put(b"same")
    assert store.put(b"same") == digest
    assert len(_requests(server, "PUT")) == 1


def test_put_if_absent_twice_keeps_one_object(store, stub):
    server, _ = stub
    first = store.put_if_absent(b"same")
    assert store.put_if_absent(b"same") == first
    assert list(server.objects) == [store.key_for_digest(first)]
    assert len(_requests(server, "PUT")) == 1


def test_put_if_absent_treats_a_412_race_as_success(store, stub):
    server, _ = stub
    server.simulate_race = True
    digest = store.put_if_absent(b"raced")
    assert digest == digest_bytes(b"raced")
    assert server.objects == {store.key_for_digest(digest): b"raced"}
    assert len(_requests(server, "PUT")) == 1


def test_get_detects_tampered_bytes(store, stub):
    server, _ = stub
    digest = store.put(b"original")
    server.tamper.add(store.key_for_digest(digest))
    assert store.exists(digest)
    with pytest.raises(ObjectCorrupted):
        store.get(digest)


def test_get_of_an_absent_digest_raises_not_found_without_retry(store, stub, sleeps):
    server, _ = stub
    digest = digest_bytes(b"absent")
    assert not store.exists(digest)
    with pytest.raises(ObjectNotFound):
        store.get(digest)
    assert sleeps == []


@pytest.mark.parametrize(
    "key", ["../../etc/passwd", "not-a-digest", digest_bytes(b"x").upper(), "", "a" * 63]
)
def test_invalid_digests_raise_before_any_http(store, stub, key):
    server, _ = stub
    with pytest.raises(InvalidDigest):
        store.get(key)
    with pytest.raises(InvalidDigest):
        store.exists(key)
    assert server.requests == []


def test_authorization_header_uses_sigv4_with_the_expected_scope(store, stub):
    server, _ = stub
    store.put(b"signed")
    authorization = _requests(server, "PUT")[-1]["headers"]["authorization"]
    assert authorization.startswith("AWS4-HMAC-SHA256 ")
    assert "Credential=test-access/" in authorization
    assert "/us-east-1/s3/aws4_request" in authorization
    assert "SignedHeaders=host;x-amz-content-sha256;x-amz-date" in authorization
    assert "Signature=" in authorization


def test_session_token_is_sent_and_signed(stub, sleeps, monkeypatch):
    server, endpoint = stub
    for name in _AWS_ENV:
        monkeypatch.delenv(name, raising=False)
    token_store = _make_store(endpoint, sleeps, session_token="session-token")
    token_store.put(b"tokenised")
    put = _requests(server, "PUT")[-1]
    assert put["headers"]["x-amz-security-token"] == "session-token"
    assert "x-amz-security-token" in put["headers"]["authorization"]


def test_signing_helpers_are_pure_and_structured():
    key = _signing_key("secret", "20260101", "eu-west-1")
    assert len(key) == 32
    assert key == S3ObjectStore._signing_key("secret", "20260101", "eu-west-1")
    assert key != _signing_key("secret", "20260101", "us-east-1")
    payload_hash = hashlib.sha256(b"").hexdigest()
    canonical = _canonical_request(
        "GET",
        "/test-bucket/objects/sha256/ab/" + "a" * 64,
        "list-type=2&prefix=objects%2Fsha256%2F",
        {
            "Host": "example.test",
            "X-Amz-Date": "20260101T000000Z",
            "X-Amz-Content-Sha256": payload_hash,
        },
        ["host", "x-amz-date", "x-amz-content-sha256"],
        payload_hash,
    )
    lines = canonical.split("\n")
    assert lines[0] == "GET"
    assert lines[1].startswith("/test-bucket/objects/sha256/ab/")
    assert lines[2] == "list-type=2&prefix=objects%2Fsha256%2F"
    assert "host:example.test\n" in canonical
    assert lines[-2] == "host;x-amz-content-sha256;x-amz-date"
    assert lines[-1] == payload_hash


def test_retry_after_a_500_succeeds_on_the_second_put(store, stub, sleeps):
    server, _ = stub
    server.fail_puts = 1
    digest = store.put(b"retried")
    assert store.get(digest) == b"retried"
    assert len(_requests(server, "PUT")) == 2
    assert sleeps == [0.1]


def test_retry_is_bounded_and_reports_the_status(store, stub, sleeps):
    server, _ = stub
    server.fail_puts = 3
    with pytest.raises(ObjectStoreError) as raised:
        store.put(b"never lands")
    assert raised.value.status == 500
    assert len(_requests(server, "PUT")) == 3
    assert sleeps == [0.1, 0.3]


def test_iter_digests_paginates_list_responses(store, stub):
    server, _ = stub
    digests = [store.put(f"object-{index}".encode()) for index in range(3)]
    assert sorted(store.iter_digests()) == sorted(digests)
    lists = [request for request in _requests(server, "GET") if "list-type=2" in request["path"]]
    assert len(lists) == 2
    assert "continuation-token=" in lists[1]["path"]


def test_credentials_fall_back_to_the_environment(stub, sleeps, monkeypatch):
    server, endpoint = stub
    for name in _AWS_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "env-access")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "env-secret")
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    env_store = S3ObjectStore("test-bucket", endpoint_url=endpoint, sleep=sleeps.append)
    env_store.put(b"from env")
    authorization = _requests(server, "PUT")[-1]["headers"]["authorization"]
    assert "Credential=env-access/" in authorization
    assert "/eu-west-1/s3/aws4_request" in authorization


def test_missing_credentials_raise_at_first_use_not_at_construction(stub, sleeps, monkeypatch):
    server, endpoint = stub
    for name in _AWS_ENV:
        monkeypatch.delenv(name, raising=False)
    anonymous = S3ObjectStore("test-bucket", endpoint_url=endpoint, sleep=sleeps.append)
    with pytest.raises(MissingCredentialsError):
        anonymous.get(digest_bytes(b"x"))
    assert issubclass(MissingCredentialsError, ObjectStoreError)
    assert server.requests == []


def test_the_s3_store_satisfies_the_protocol(store):
    assert isinstance(store, ObjectStore)
