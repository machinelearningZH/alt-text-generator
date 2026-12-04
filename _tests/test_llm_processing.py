from base64 import b64decode
from collections.abc import Iterator
from io import BytesIO
from json import JSONDecodeError
from unittest.mock import Mock

import pytest
import requests
from openai.types.chat import ChatCompletion

from _core import llm_processing
from _core.config import config
from _core.http_client import get_http_client
from _core.llm_processing import AltTextGenerator
from _core.models import ImageInfo

IMAGE_URL = "https://example.test/bridge.jpg"
PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63606060000000040001f61738550000000049454e44ae426082"
)


def completion(reason: str, content: str | None) -> ChatCompletion:
    return ChatCompletion.model_validate(
        {
            "id": "test-completion",
            "object": "chat.completion",
            "created": 0,
            "model": "test-model",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": reason,
                    "message": {"role": "assistant", "content": content},
                }
            ],
        }
    )


@pytest.fixture
def generator(monkeypatch: pytest.MonkeyPatch) -> Iterator[AltTextGenerator]:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only")
    monkeypatch.setattr(llm_processing, "load_dotenv", lambda *_: None)
    instance = AltTextGenerator()
    try:
        yield instance
    finally:
        instance.client.close()


@pytest.fixture
def remote_image(monkeypatch: pytest.MonkeyPatch) -> Iterator[requests.Response]:
    with BytesIO(PNG_BYTES) as body, requests.Response() as response:
        response.url = IMAGE_URL
        response.status_code = 200
        response.headers["Content-Type"] = "image/jpeg"
        response.raw = body
        monkeypatch.setattr(get_http_client(), "get", Mock(return_value=response))
        yield response


def mock_completions(generator: AltTextGenerator, *responses: ChatCompletion) -> Mock:
    create = Mock(side_effect=responses)
    generator.client.chat.completions.create = create
    return create


@pytest.mark.parametrize(
    ("original_alt", "prompt_text"),
    [
        (None, "alt-Attribut fehlt"),
        ("", 'Leeres alt-Attribut (alt=""'),
        ("Holzsteg im Sommer", "Holzsteg im Sommer"),
    ],
)
def test_remote_generation_submits_decoded_image_type_and_page_context(
    generator: AltTextGenerator,
    remote_image: requests.Response,
    original_alt: str | None,
    prompt_text: str,
) -> None:
    create = mock_completions(generator, completion("stop", """  'Weiße "Brücke"'  """))

    result = generator.generate_alt_text(
        ImageInfo(IMAGE_URL, original_alt, "Historischer Weg am See")
    )

    assert result == 'Weisse "Brücke"'
    create.assert_called_once()
    [message] = create.call_args.kwargs["messages"]
    assert message["role"] == "user"
    prompt, image = message["content"]
    assert prompt["type"] == "text"
    assert prompt_text in prompt["text"]
    assert "Historischer Weg am See" in prompt["text"]
    assert image["type"] == "image_url"
    prefix, encoded = image["image_url"]["url"].split(",", 1)
    assert prefix == "data:image/png;base64"
    assert b64decode(encoded, validate=True) == PNG_BYTES


@pytest.mark.parametrize("rejection", ["not_an_image", "oversized", "http_error"])
def test_rejected_remote_image_never_reaches_provider(
    generator: AltTextGenerator,
    remote_image: requests.Response,
    monkeypatch: pytest.MonkeyPatch,
    rejection: str,
) -> None:
    if rejection == "not_an_image":
        remote_image.headers["Content-Type"] = "text/html"
    elif rejection == "oversized":
        monkeypatch.setitem(config["images"], "max_download_bytes", len(PNG_BYTES) - 1)
    else:
        remote_image.status_code = 404
    create = mock_completions(generator)

    assert generator.generate_alt_text(ImageInfo(IMAGE_URL)) is None
    create.assert_not_called()
    assert remote_image.raw.closed


@pytest.mark.parametrize(
    ("retry_reason", "expected"), [("stop", "Weisse Brücke"), ("length", None)]
)
def test_truncated_completion_gets_one_larger_retry(
    generator: AltTextGenerator,
    monkeypatch: pytest.MonkeyPatch,
    retry_reason: str,
    expected: str | None,
) -> None:
    monkeypatch.setitem(config["llm"], "max_tokens", 128)
    monkeypatch.setitem(config["llm"], "retry_max_tokens", 512)
    create = mock_completions(
        generator,
        completion("length", "Teiltext"),
        completion(retry_reason, '"Weiße Brücke"'),
    )

    assert generator.generate_alt_text_from_bytes(PNG_BYTES) == expected
    first, retry = create.call_args_list
    assert (first.kwargs["max_tokens"], retry.kwargs["max_tokens"]) == (128, 512)
    assert first.kwargs["messages"] == retry.kwargs["messages"]


@pytest.mark.parametrize(
    ("reason", "content"),
    [("content_filter", "Entwurf"), ("stop", '"  "'), ("stop", None)],
)
def test_unusable_completion_is_not_retried(
    generator: AltTextGenerator, reason: str, content: str | None
) -> None:
    create = mock_completions(generator, completion(reason, content))

    assert generator.generate_alt_text_from_bytes(PNG_BYTES) is None
    create.assert_called_once()


def test_invalid_input_bytes_do_not_reach_provider(generator: AltTextGenerator) -> None:
    create = mock_completions(generator)

    assert generator.generate_alt_text_from_bytes(PNG_BYTES[:32]) is None
    create.assert_not_called()


def test_malformed_provider_json_fails_without_escaping(
    generator: AltTextGenerator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def invalid_json(**parameters: object) -> ChatCompletion:
        raise JSONDecodeError("Invalid JSON", "invalid", 0)

    monkeypatch.setattr(generator.client.chat.completions, "create", invalid_json)

    assert generator.generate_alt_text_from_bytes(PNG_BYTES) is None
