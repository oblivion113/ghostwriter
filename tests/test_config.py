from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from wellspring.config import (
    DEFAULT_REWRITE_PROMPT,
    ConfigStore,
    RewriteApiConfig,
    WellspringConfig,
    open_config_file,
)


def test_config_store_creates_editable_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.js"

    config = ConfigStore(path).load()

    assert path.is_file()
    assert path.stat().st_mode & 0o777 == 0o600
    assert config.ui.theme == "obsidian-ink"
    assert config.prompt_templates.directory == tmp_path / "prompts"
    assert config.prompt_templates.directory.is_dir()
    assert config.file_search.include_hidden is False
    assert config.file_search.path_display == "auto"
    assert "node_modules" in config.file_search.skipped_directories
    source = path.read_text(encoding="utf-8")
    assert source.startswith("export default ")
    assert "promptTemplates" in source
    assert "fileSearch" in source
    assert config.rewrite.api.base_url == "https://api.deepseek.com"
    assert config.rewrite.api.model == "deepseek-flash"
    assert config.rewrite.api.api_key_env == "WELLSPRING_API_KEY"
    assert config.rewrite.system_prompt
    assert config.rewrite.instructions == ""
    assert "{text}" in config.rewrite.prompt


def test_existing_config_is_updated_with_prompt_template_directory(
    tmp_path: Path,
) -> None:
    path = tmp_path / "settings.js"
    path.write_text('export default {"version": 1};\n', encoding="utf-8")

    config = ConfigStore(path).load()

    assert config.prompt_templates.directory == tmp_path / "prompts"
    assert config.prompt_templates.directory.is_dir()


def test_config_loads_api_languages_and_custom_prompt(tmp_path: Path) -> None:
    path = tmp_path / "settings.js"
    payload = {
        "version": 1,
        "ui": {"theme": "sumi-jade"},
        "promptTemplates": {"directory": "~/.pi/agent/prompts"},
        "fileSearch": {
            "includeHidden": True,
            "pathDisplay": "full",
            "skipDirectories": ["node_modules", "__pycache__"],
            "ignoreFiles": ["~/.config/search/ignore"],
            # Unknown leftover keys from older configs should be tolerated cleanly.
            "fzfOptions": ["--exact"],
            "useGlobalFzfOptions": False,
        },
        "rewrite": {
            "api": {
                "baseUrl": "https://example.com/v1",
                "model": "custom-model",
                "apiKeyEnv": "CUSTOM_KEY",
                "maxOutputTokens": 4096,
            },
            "systemPrompt": "Custom system prompt",
            "targetLanguages": ["English", "French"],
            "defaultTargetLanguage": "French",
            "instructions": "Use a direct tone.",
            "prompt": "Write in {target_language}.\n{instructions}\n{text}",
        },
    }
    path.write_text(f"export default {json.dumps(payload)};\n", encoding="utf-8")

    config = ConfigStore(path).load()

    assert config.ui.theme == "sumi-jade"
    assert config.prompt_templates.directory == Path.home() / ".pi/agent/prompts"
    assert config.file_search.include_hidden
    assert config.file_search.path_display == "full"
    assert config.file_search.ignore_files[0].is_absolute()
    assert config.rewrite.api.model == "custom-model"
    assert config.rewrite.api.max_output_tokens == 4096
    assert config.rewrite.system_prompt == "Custom system prompt"
    assert config.rewrite.default_target_language == "French"
    assert config.rewrite.instructions == "Use a direct tone."


def test_config_rejects_invalid_prompt_template_directory() -> None:
    with pytest.raises(TypeError, match="promptTemplates.directory"):
        WellspringConfig.from_dict({"version": 1, "promptTemplates": {"directory": ""}})


def test_config_rejects_unknown_theme() -> None:
    with pytest.raises(ValueError, match="ui.theme"):
        WellspringConfig.from_dict({"version": 1, "ui": {"theme": "unknown"}})


def test_config_rejects_unknown_attachment_path_display() -> None:
    with pytest.raises(ValueError, match="fileSearch.pathDisplay"):
        WellspringConfig.from_dict({"version": 1, "fileSearch": {"pathDisplay": "relative"}})


def test_config_reload_reports_invalid_edits_without_replacing_them(tmp_path: Path) -> None:
    path = tmp_path / "settings.js"
    invalid = 'export default {"version": 1, "rewrite": '
    path.write_text(invalid, encoding="utf-8")

    with pytest.raises(ValueError):
        ConfigStore(path).reload()

    assert path.read_text(encoding="utf-8") == invalid


def test_open_config_uses_detached_desktop_opener(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "settings.js"
    path.write_text("export default {};", encoding="utf-8")
    opener = tmp_path / "xdg-open"
    opener.touch()
    popen = Mock()
    monkeypatch.setattr("wellspring.config.sys.platform", "linux")
    monkeypatch.setattr("wellspring.config.shutil.which", lambda _name: str(opener))
    monkeypatch.setattr("wellspring.config.subprocess.Popen", popen)

    open_config_file(path)

    args, kwargs = popen.call_args
    assert args[0] == [str(opener), str(path)]
    assert kwargs["start_new_session"] is True


def test_invalid_config_is_quarantined_and_replaced(tmp_path: Path) -> None:
    path = tmp_path / "settings.js"
    payload = {
        "version": 1,
        "rewrite": {
            "targetLanguages": ["English"],
            "prompt": "missing text placeholder",
        },
    }
    path.write_text(f"export default {json.dumps(payload)};\n", encoding="utf-8")

    store = ConfigStore(path)
    config = store.load()

    assert config.rewrite.prompt == DEFAULT_REWRITE_PROMPT
    assert store.recovered_path in list(tmp_path.glob("settings.broken-*.js"))


@pytest.mark.parametrize(
    "api",
    [
        {"baseUrl": "not a URL"},
        {"baseUrl": "http://example.com"},
        {"baseUrl": "https://example.com:invalid"},
        {"baseUrl": "https://example.com:99999"},
        {"baseUrl": "https://exa mple.com"},
        {"baseUrl": "https://user:secret@example.com"},
        {"baseUrl": "https://example.com?key=x"},
        {"model": ""},
        {"apiKey": None},
        {"apiKey": "key\nvalue"},
        {"timeoutSeconds": -1},
        {"timeoutSeconds": True},
        {"timeoutSeconds": float("nan")},
        {"maxOutputTokens": 0},
        {"maxOutputTokens": 1.5},
        {"maxOutputTokens": True},
    ],
)
def test_api_config_rejects_invalid_values(api: dict) -> None:
    with pytest.raises((TypeError, ValueError)):
        RewriteApiConfig.from_dict(api)


def test_api_config_round_trip_and_secret_repr() -> None:
    config = RewriteApiConfig.from_dict(
        {"baseUrl": "http://localhost:8080/v1/", "apiKey": "test-secret"}
    )
    assert config.base_url == "http://localhost:8080/v1"
    assert "test-secret" not in repr(config)
    assert RewriteApiConfig.from_dict(config.to_dict()) == config


def test_file_search_scope_and_priority_settings_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "settings.js"
    payload = {
        "version": 1,
        "fileSearch": {
            "searchRoots": ["~/code", "~/notes"],
            "priorityDirectories": ["src", "docs"],
            "excludePatterns": ["*.pyc", "*.min.js"],
            "excludePaths": ["~/Library"],
            "respectGitignore": True,
            "maxDepth": 6,
            "maxIndexedFiles": 5000,
            "indexer": "rg",
            "systemSearch": False,
            "systemSearchRoots": ["~/Documents"],
        },
    }
    path.write_text(f"export default {json.dumps(payload)};\n", encoding="utf-8")

    config = ConfigStore(path).load()
    search = config.file_search

    assert search.search_roots == (Path.home() / "code", Path.home() / "notes")
    assert search.priority_directories == ("src", "docs")
    assert search.exclude_patterns == ("*.pyc", "*.min.js")
    assert search.exclude_paths == (Path.home() / "Library",)
    assert search.respect_gitignore is True
    assert search.max_depth == 6
    assert search.max_indexed_files == 5000
    assert search.indexer == "rg"
    assert search.system_search is False
    assert search.system_search_roots == (Path.home() / "Documents",)
    assert WellspringConfig.from_dict(config.to_dict()).file_search == search


@pytest.mark.parametrize(
    "bad_search",
    [
        {"indexer": "unknown"},
        {"maxDepth": 0},
        {"maxDepth": True},
        {"maxIndexedFiles": -1},
        {"systemSearch": "no"},
        {"respectGitignore": "yes"},
        {"searchRoots": [""]},
        {"excludePatterns": ["bad\0glob"]},
    ],
)
def test_file_search_rejects_invalid_scope_options(bad_search: dict) -> None:
    with pytest.raises((TypeError, ValueError)):
        WellspringConfig.from_dict({"version": 1, "fileSearch": bad_search})
