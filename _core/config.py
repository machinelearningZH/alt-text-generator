import logging
from pathlib import Path
from typing import Any, TypedDict, cast

import yaml

VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class ConfigError(ValueError):
    """Raised when config.yaml is missing required fields or has invalid values."""


class ApiConfig(TypedDict):
    """API endpoint configuration."""

    openrouter_base_url: str


class LlmConfig(TypedDict):
    """LLM model, concurrency, and token budget configuration."""

    default_model: str
    max_workers: int
    max_tokens: int
    retry_max_tokens: int


class ImagesConfig(TypedDict):
    """Image format and size limit configuration."""

    supported_extensions: list[str]
    max_download_bytes: int
    max_upload_pixels: int
    model_max_upload_edge: int
    model_max_upload_bytes: int


class LoggingConfig(TypedDict):
    """Logging configuration."""

    log_level: str


class RequestsConfig(TypedDict):
    """HTTP client request configuration."""

    timeout: int
    max_html_bytes: int
    user_agent: str


class HtmlParsingConfig(TypedDict):
    """HTML context extraction configuration."""

    max_context_elements: int
    max_context_chars: int
    context_search_depth: int
    minimal_text_length: int


class UiConfig(TypedDict):
    """Streamlit UI configuration."""

    max_context_display: int
    image_display_width: int
    max_page_images: int


class ExcelConfig(TypedDict):
    """Excel export column label configuration."""

    image_url: str
    alt_text_bisher: str
    vorgeschlagener_alt_text: str
    alt_status: str
    generation_status: str


class AppConfig(TypedDict):
    """Top-level validated application configuration."""

    app_name: str
    env_file: str
    api: ApiConfig
    llm: LlmConfig
    images: ImagesConfig
    logging: LoggingConfig
    requests: RequestsConfig
    html_parsing: HtmlParsingConfig
    ui: UiConfig
    excel: ExcelConfig


def _require_mapping(data: object, name: str) -> dict[str, object]:
    if not isinstance(data, dict):
        raise ConfigError(f"Config section '{name}' must be a mapping.")
    return data


def _require_str(mapping: dict[str, object], key: str, section: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"Config '{section}.{key}' must be a non-empty string.")
    return value


def _require_positive_int(mapping: dict[str, object], key: str, section: str) -> int:
    value = mapping.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"Config '{section}.{key}' must be a positive integer.")
    return value


def _require_extensions(
    mapping: dict[str, object], key: str, section: str
) -> list[str]:
    value = mapping.get(key)
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(item, str) or not item.startswith(".") for item in value)
    ):
        raise ConfigError(
            f"Config '{section}.{key}' must be a non-empty list of extensions starting with '.'."
        )
    return value


def validate_config(raw: object) -> AppConfig:
    """Validate raw YAML configuration data and return a typed AppConfig."""
    root = _require_mapping(raw, "root")

    api_raw = _require_mapping(root.get("api"), "api")
    base_url = _require_str(api_raw, "openrouter_base_url", "api")
    if not base_url.startswith(("http://", "https://")):
        raise ConfigError(
            "Config 'api.openrouter_base_url' must start with http:// or https://."
        )

    llm_raw = _require_mapping(root.get("llm"), "llm")
    images_raw = _require_mapping(root.get("images"), "images")
    logging_raw = _require_mapping(root.get("logging"), "logging")
    log_level = _require_str(logging_raw, "log_level", "logging").upper()
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigError(
            f"Config 'logging.log_level' must be one of {sorted(VALID_LOG_LEVELS)}."
        )

    requests_raw = _require_mapping(root.get("requests"), "requests")
    html_raw = _require_mapping(root.get("html_parsing"), "html_parsing")
    ui_raw = _require_mapping(root.get("ui"), "ui")
    excel_raw = _require_mapping(root.get("excel"), "excel")

    return {
        "app_name": _require_str(root, "app_name", "root"),
        "env_file": _require_str(root, "env_file", "root"),
        "api": {
            "openrouter_base_url": base_url,
        },
        "llm": {
            "default_model": _require_str(llm_raw, "default_model", "llm"),
            "max_workers": _require_positive_int(llm_raw, "max_workers", "llm"),
            "max_tokens": _require_positive_int(llm_raw, "max_tokens", "llm"),
            "retry_max_tokens": _require_positive_int(
                llm_raw, "retry_max_tokens", "llm"
            ),
        },
        "images": {
            "supported_extensions": _require_extensions(
                images_raw, "supported_extensions", "images"
            ),
            "max_download_bytes": _require_positive_int(
                images_raw, "max_download_bytes", "images"
            ),
            "max_upload_pixels": _require_positive_int(
                images_raw, "max_upload_pixels", "images"
            ),
            "model_max_upload_edge": _require_positive_int(
                images_raw, "model_max_upload_edge", "images"
            ),
            "model_max_upload_bytes": _require_positive_int(
                images_raw, "model_max_upload_bytes", "images"
            ),
        },
        "logging": {
            "log_level": log_level,
        },
        "requests": {
            "timeout": _require_positive_int(requests_raw, "timeout", "requests"),
            "max_html_bytes": _require_positive_int(
                requests_raw, "max_html_bytes", "requests"
            ),
            "user_agent": _require_str(requests_raw, "user_agent", "requests"),
        },
        "html_parsing": {
            "max_context_elements": _require_positive_int(
                html_raw, "max_context_elements", "html_parsing"
            ),
            "max_context_chars": _require_positive_int(
                html_raw, "max_context_chars", "html_parsing"
            ),
            "context_search_depth": _require_positive_int(
                html_raw, "context_search_depth", "html_parsing"
            ),
            "minimal_text_length": _require_positive_int(
                html_raw, "minimal_text_length", "html_parsing"
            ),
        },
        "ui": {
            "max_context_display": _require_positive_int(
                ui_raw, "max_context_display", "ui"
            ),
            "image_display_width": _require_positive_int(
                ui_raw, "image_display_width", "ui"
            ),
            "max_page_images": _require_positive_int(ui_raw, "max_page_images", "ui"),
        },
        "excel": {
            "image_url": _require_str(excel_raw, "image_url", "excel"),
            "alt_text_bisher": _require_str(excel_raw, "alt_text_bisher", "excel"),
            "vorgeschlagener_alt_text": _require_str(
                excel_raw, "vorgeschlagener_alt_text", "excel"
            ),
            "alt_status": _require_str(excel_raw, "alt_status", "excel"),
            "generation_status": _require_str(excel_raw, "generation_status", "excel"),
        },
    }


class Config:
    """Validated configuration loaded from config.yaml."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._yaml_config = self._load_yaml_config(config_path)
        self.log_level: int = getattr(
            logging, self._yaml_config["logging"]["log_level"]
        )

    def _load_yaml_config(self, config_path: Path | None = None) -> AppConfig:
        """Load and validate the YAML configuration file."""
        path = config_path or Path(__file__).parent.parent / "config.yaml"
        with path.open(encoding="utf-8") as config_file:
            raw = yaml.safe_load(config_file)
        return validate_config(raw)

    @property
    def data(self) -> AppConfig:
        """Return the validated typed configuration mapping."""
        return self._yaml_config

    def __getitem__(self, key: str) -> Any:  # noqa: ANN401
        """Allow dictionary-like access to YAML config sections."""
        return cast(dict[str, Any], self._yaml_config)[key]


# Create a single instance to be imported by other modules
config = Config()
