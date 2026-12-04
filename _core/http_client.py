import atexit
from urllib.parse import urlsplit

import requests

from .config import config

STREAM_CHUNK_SIZE = 64 * 1024


class ResponseTooLargeError(ValueError):
    """The response exceeds the configured byte limit."""


def is_http_url(url: str) -> bool:
    """Return whether a URL uses HTTP or HTTPS and has a valid host and port."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and port != 0


def read_response_bytes(response: requests.Response, max_bytes: int) -> bytes:
    """Read a streamed response body within its byte budget."""
    try:
        content_length = int(response.headers.get("Content-Length", ""))
    except ValueError:
        content_length = None

    if content_length is not None and content_length > max_bytes:
        raise ResponseTooLargeError(f"Response exceeds the {max_bytes}-byte limit")

    buffer = bytearray()
    for chunk in response.iter_content(chunk_size=STREAM_CHUNK_SIZE):
        if len(chunk) > max_bytes - len(buffer):
            raise ResponseTooLargeError(f"Response exceeds the {max_bytes}-byte limit")
        buffer.extend(chunk)
    return bytes(buffer)


class HttpClient:
    """Shared HTTP client with configured session."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": config["requests"]["user_agent"]})
        self.timeout = config["requests"]["timeout"]

    def get(
        self,
        url: str,
        *,
        stream: bool = False,
        timeout: float | tuple[float, float] | None = None,
    ) -> requests.Response:
        """Make a GET request with configured timeout."""
        effective_timeout = self.timeout if timeout is None else timeout
        return self.session.get(url, stream=stream, timeout=effective_timeout)

    def close(self) -> None:
        """Close the session."""
        self.session.close()


# Global instance to be shared across modules
_http_client: HttpClient | None = None


def get_http_client() -> HttpClient:
    """Get the global HTTP client instance."""
    global _http_client
    if _http_client is None:
        _http_client = HttpClient()
        # Ensure cleanup on exit
        atexit.register(close_http_client)
    return _http_client


def close_http_client() -> None:
    """Close the global HTTP client."""
    global _http_client
    if _http_client is not None:
        _http_client.close()
        _http_client = None
