import copy
import logging
from pathlib import Path

import pytest
import yaml

from _core.config import Config, ConfigError, validate_config


def _valid_raw_config() -> dict:
    config_path = Path(__file__).parent.parent / "config.yaml"
    with config_path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def test_default_config_loads_and_sets_log_level():
    loaded = Config()
    assert loaded["app_name"] == "Alt-Text-Generator"
    assert loaded.log_level == logging.INFO
    assert loaded["llm"]["max_workers"] > 0


def test_config_loads_from_custom_path(tmp_path):
    raw = _valid_raw_config()
    raw["logging"]["log_level"] = "debug"
    custom = tmp_path / "config.yaml"
    custom.write_text(yaml.safe_dump(raw), encoding="utf-8")

    loaded = Config(custom)
    assert loaded.log_level == logging.DEBUG
    assert loaded["logging"]["log_level"] == "DEBUG"


def test_validate_config_rejects_non_mapping_root():
    with pytest.raises(ConfigError, match="root"):
        validate_config(["not", "a", "mapping"])


def test_validate_config_rejects_invalid_log_level():
    raw = copy.deepcopy(_valid_raw_config())
    raw["logging"]["log_level"] = "VERBOSE"
    with pytest.raises(ConfigError, match="logging.log_level"):
        validate_config(raw)


def test_validate_config_rejects_non_http_base_url():
    raw = copy.deepcopy(_valid_raw_config())
    raw["api"]["openrouter_base_url"] = "ftp://example.com"
    with pytest.raises(ConfigError, match="openrouter_base_url"):
        validate_config(raw)


@pytest.mark.parametrize("bad_value", [0, -5, True, "10"])
def test_validate_config_rejects_invalid_positive_int(bad_value):
    raw = copy.deepcopy(_valid_raw_config())
    raw["llm"]["max_workers"] = bad_value
    with pytest.raises(ConfigError, match="llm.max_workers"):
        validate_config(raw)


@pytest.mark.parametrize("bad_extensions", [[], ["jpg"], [".png", 123]])
def test_validate_config_rejects_invalid_extensions(bad_extensions):
    raw = copy.deepcopy(_valid_raw_config())
    raw["images"]["supported_extensions"] = bad_extensions
    with pytest.raises(ConfigError, match="supported_extensions"):
        validate_config(raw)
