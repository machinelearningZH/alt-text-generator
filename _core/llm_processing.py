import os
from json import JSONDecodeError
from pathlib import Path

import requests
from dotenv import load_dotenv
from openai import APIStatusError, OpenAI, OpenAIError
from openai.types.chat import ChatCompletionMessageParam

from .config import config
from .http_client import (
    ResponseTooLargeError,
    get_http_client,
    is_http_url,
    read_response_bytes,
)
from .image_upload import ImagePreparationError, PreparedImage, prepare_image
from .logger import get_logger
from .models import ImageInfo
from .prompts import ALT_TEXT_PROMPT
from .utils import clean_alt_text, encode_image_to_base64

logger = get_logger(__name__)


class AltTextGenerator:
    """AI service for generating German alt text for images."""

    def __init__(self) -> None:
        env_path = Path(config["env_file"])
        load_dotenv(env_path if env_path.exists() else None)
        api_key = os.getenv("OPENROUTER_API_KEY")
        if not api_key:
            raise ValueError(
                "OPENROUTER_API_KEY is required but not found in environment variables"
            )

        self.client = OpenAI(
            base_url=config["api"]["openrouter_base_url"], api_key=api_key
        )
        self.model = config["llm"]["default_model"]

    def download_image(self, image_url: str) -> bytes | None:
        """Download an HTTP(S) image within the configured byte limit."""
        if not is_http_url(image_url):
            logger.warning("Rejected invalid image URL")
            return None

        try:
            with get_http_client().get(image_url, stream=True) as response:
                response.raise_for_status()
                if (
                    not response.headers.get("content-type", "")
                    .lower()
                    .startswith("image/")
                ):
                    logger.warning("Remote image response had a different content type")
                    return None
                return read_response_bytes(
                    response, config["images"]["max_download_bytes"]
                )
        except ResponseTooLargeError:
            logger.warning("Remote image exceeded the download size limit")
        except requests.RequestException:
            logger.exception("Remote image request failed")
        return None

    def create_prompt(self, context: str, current_alt: str | None) -> str:
        """Create the prompt for alt text generation."""
        if current_alt is None:
            current_alt = "Kein Alt-Text vorhanden (alt-Attribut fehlt)"
        elif current_alt == "":
            current_alt = 'Leeres alt-Attribut (alt="", möglicherweise dekorativ)'
        return ALT_TEXT_PROMPT.format(
            context=context or "Kein Kontext verfügbar", current_alt=current_alt
        )

    def generate_alt_text(self, image_info: ImageInfo) -> str | None:
        """Download a remote image and generate its German alt text."""
        image_bytes = self.download_image(image_info.url)
        if not image_bytes:
            return None
        return self.generate_alt_text_from_bytes(
            image_bytes, context=image_info.context, current_alt=image_info.alt_text
        )

    def generate_alt_text_from_bytes(
        self, image_bytes: bytes, *, context: str = "", current_alt: str | None = None
    ) -> str | None:
        """Prepare image bytes and generate German alt text."""
        try:
            image = prepare_image(image_bytes)
        except ImagePreparationError:
            logger.warning("Image preparation failed", exc_info=True)
            return None
        return self.generate_alt_text_for_image(
            image, context=context, current_alt=current_alt
        )

    def generate_alt_text_for_image(
        self, image: PreparedImage, *, context: str = "", current_alt: str | None = None
    ) -> str | None:
        """Generate German alt text from an image that has already been prepared."""
        encoded_image = encode_image_to_base64(image.content)
        messages: list[ChatCompletionMessageParam] = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": self.create_prompt(context, current_alt)},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{image.mime_type};base64,{encoded_image}"
                        },
                    },
                ],
            }
        ]

        max_tokens = config["llm"]["max_tokens"]
        retry_max_tokens = config["llm"].get("retry_max_tokens", max_tokens)
        budgets = (
            (max_tokens, retry_max_tokens)
            if retry_max_tokens > max_tokens
            else (max_tokens,)
        )
        try:
            for budget in budgets:
                response = self.client.chat.completions.create(
                    model=self.model, messages=messages, max_tokens=budget
                )
                if not response.choices:
                    logger.error("Alt-text response contained no choices")
                    return None

                choice = response.choices[0]
                if choice.finish_reason == "length":
                    logger.warning(
                        "Alt-text completion hit the token limit (%d)", budget
                    )
                    continue
                if choice.finish_reason != "stop":
                    logger.error("Alt-text completion did not finish normally")
                    return None

                alt_text = clean_alt_text(choice.message.content or "")
                if not alt_text:
                    logger.error("Alt-text response contained no usable text")
                return alt_text or None
        except APIStatusError as error:
            logger.error("Alt-text provider returned HTTP %d", error.status_code)
        except OpenAIError:
            logger.exception("Alt-text provider request failed")
        except (AttributeError, JSONDecodeError, TypeError):
            logger.exception("Alt-text provider returned a malformed response")
        return None
