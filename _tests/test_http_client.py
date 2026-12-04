from io import BytesIO

import pytest
import requests
import requests.adapters

from _core.config import config
from _core.http_client import HttpClient, ResponseTooLargeError, read_response_bytes


class FragmentedBody(BytesIO):
    """Return small chunks even when the caller requests a larger read."""

    def read(self, size: int | None = -1, /) -> bytes:
        chunk_size = 2 if size is None or size < 0 else min(size, 2)
        return super().read(chunk_size)


def test_oversized_content_length_rejects_without_reading_body() -> None:
    with requests.Response() as response:
        response.headers["Content-Length"] = "9"
        response.raw = BytesIO(b"hello")

        with pytest.raises(ResponseTooLargeError):
            read_response_bytes(response, 5)

        assert response.raw.tell() == 0


def test_stream_accepts_multiple_chunks_at_the_byte_limit() -> None:
    with FragmentedBody(b"hello") as body, requests.Response() as response:
        response.raw = body

        assert read_response_bytes(response, 5) == b"hello"


@pytest.mark.parametrize("content_length", [None, "invalid", "2"])
def test_stream_rejects_oversized_body_without_draining_it(
    content_length: str | None,
) -> None:
    with FragmentedBody(b"hello and more") as body, requests.Response() as response:
        if content_length is not None:
            response.headers["Content-Length"] = content_length
        response.raw = body

        with pytest.raises(ResponseTooLargeError):
            read_response_bytes(response, 4)

        assert body.tell() < len(body.getvalue())


@pytest.mark.parametrize(("timeout", "expected_timeout"), [(None, 7), (2, 2)])
def test_get_applies_request_settings_at_the_transport(
    monkeypatch: pytest.MonkeyPatch, timeout: int | None, expected_timeout: int
) -> None:
    url = "https://example.test/image.png"
    monkeypatch.setitem(config["requests"], "user_agent", "Example Image Client")
    monkeypatch.setitem(config["requests"], "timeout", 7)

    def send(
        adapter: requests.adapters.HTTPAdapter,
        request: requests.PreparedRequest,
        **kwargs: object,
    ) -> requests.Response:
        assert request.method == "GET"
        assert request.url == url
        assert request.headers["User-Agent"] == "Example Image Client"
        assert kwargs["timeout"] == expected_timeout
        assert kwargs["stream"] is True
        response = requests.Response()
        response.url = url
        response.status_code = 200
        response.raw = BytesIO(b"image data")
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    client = HttpClient()
    try:
        with client.get(url, stream=True, timeout=timeout) as response:
            assert response.content == b"image data"
    finally:
        client.close()
