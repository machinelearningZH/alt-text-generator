from json import JSONDecodeError
from types import SimpleNamespace

import pytest
from openai.types.chat import ChatCompletion

from _core.config import config
from _core.llm_processing import AltTextGenerator
from _core.models import ImageInfo

IMAGE_URL = "https://example.test/bridge.png"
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
def generator(monkeypatch: pytest.MonkeyPatch) -> AltTextGenerator:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only")
    monkeypatch.setattr(AltTextGenerator, "download_image", lambda self, url: PNG_BYTES)
    return AltTextGenerator()


def record_completions(
    generator: AltTextGenerator, *responses: ChatCompletion
) -> list[dict[str, object]]:
    requests: list[dict[str, object]] = []
    replies = iter(responses)

    def create(**parameters: object) -> ChatCompletion:
        requests.append(parameters)
        return next(replies)

    generator.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return requests


@pytest.mark.parametrize(
    "retry_reason, expected", [("stop", "Weisse Brücke"), ("length", None)]
)
def test_truncated_completion_gets_one_larger_retry(
    generator: AltTextGenerator,
    monkeypatch: pytest.MonkeyPatch,
    retry_reason: str,
    expected: str | None,
) -> None:
    monkeypatch.setitem(config["llm"], "max_tokens", 128)
    monkeypatch.setitem(config["llm"], "retry_max_tokens", 512)
    requests = record_completions(
        generator,
        completion("length", "Teiltext"),
        completion(retry_reason, '"Weiße Brücke"'),
    )

    assert (
        generator.generate_alt_text(ImageInfo(IMAGE_URL, "", "Historische Brücke"))
        == expected
    )
    assert [request["max_tokens"] for request in requests] == [128, 512]
    assert requests[0]["messages"] == requests[1]["messages"]
    assert "Historische Brücke" in str(requests[0]["messages"])
    assert "Leeres alt-Attribut" in str(requests[0]["messages"])


@pytest.mark.parametrize(
    "reason, content", [("content_filter", "Entwurf"), ("stop", '"  "')]
)
def test_unusable_completion_is_not_retried(
    generator: AltTextGenerator, reason: str, content: str
) -> None:
    requests = record_completions(generator, completion(reason, content))

    assert generator.generate_alt_text(ImageInfo(IMAGE_URL)) is None
    assert len(requests) == 1


def test_invalid_input_bytes_do_not_reach_provider(generator: AltTextGenerator) -> None:
    requests = record_completions(generator)

    assert generator.generate_alt_text_from_bytes(PNG_BYTES[:32]) is None
    assert requests == []


def test_malformed_provider_json_fails_without_escaping(
    generator: AltTextGenerator,
) -> None:
    def invalid_json(**parameters: object) -> ChatCompletion:
        raise JSONDecodeError("Invalid JSON", "invalid", 0)

    generator.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=invalid_json))
    )

    assert generator.generate_alt_text(ImageInfo(IMAGE_URL)) is None
