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
    path = tmp_path / "config.json"

    config = ConfigStore(path).load()

    assert path.is_file()
    assert config.ui.theme == "obsidian-ink"
    assert config.prompt_templates.directory == tmp_path / "prompts"
    assert config.prompt_templates.directory.is_dir()
    assert config.file_search.include_hidden is False
    assert config.file_search.use_global_fzf_options
    assert config.file_search.path_display == "auto"
    assert "node_modules" in config.file_search.skipped_directories
    assert "promptTemplates" in path.read_text(encoding="utf-8")
    assert "fileSearch" in path.read_text(encoding="utf-8")
    assert config.rewrite.api.base_url == "https://api.deepseek.com"
    assert config.rewrite.api.model == "deepseek-flash"
    assert config.rewrite.api.api_key_env == "WELLSPRING_API_KEY"
    assert config.rewrite.system_prompt
    assert config.rewrite.instructions == ""
    assert "agents" not in json.loads(path.read_text(encoding="utf-8"))["rewrite"]
    assert "{text}" in config.rewrite.prompt


def test_existing_config_is_updated_with_prompt_template_directory(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.json"
    path.write_text('{"version": 1}', encoding="utf-8")

    ConfigStore(path).load()

    saved = json.loads(path.read_text(encoding="utf-8"))
    prompt_directory = Path(saved["promptTemplates"]["directory"])
    assert prompt_directory == tmp_path / "prompts"
    assert prompt_directory.is_dir()


def test_config_loads_api_languages_and_custom_prompt(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "ui": {"theme": "sumi-jade"},
                "promptTemplates": {"directory": "~/.pi/agent/prompts"},
                "fileSearch": {
                    "includeHidden": True,
                    "useGlobalFzfOptions": False,
                    "pathDisplay": "full",
                    "skipDirectories": ["node_modules", "__pycache__"],
                    "ignoreFiles": ["~/.config/search/ignore"],
                    "fzfOptions": ["--exact"],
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
        ),
        encoding="utf-8",
    )

    config = ConfigStore(path).load()

    assert config.ui.theme == "sumi-jade"
    assert config.prompt_templates.directory == Path.home() / ".pi/agent/prompts"
    assert config.file_search.include_hidden
    assert not config.file_search.use_global_fzf_options
    assert config.file_search.path_display == "full"
    assert config.file_search.fzf_options == ("--exact",)
    assert config.file_search.ignore_files[0].is_absolute()
    assert config.rewrite.api.model == "custom-model"
    assert config.rewrite.api.max_output_tokens == 4096
    assert config.rewrite.system_prompt == "Custom system prompt"
    assert config.rewrite.default_target_language == "French"
    assert config.rewrite.instructions == "Use a direct tone."


def test_legacy_pi_settings_are_replaced_with_direct_api_defaults() -> None:
    config = WellspringConfig.from_dict(
        {
            "version": 1,
            "rewrite": {
                "agents": [
                    {"name": "Fast", "provider": "anthropic", "model": "haiku"},
                    {"name": "Plan", "provider": "agent-plan", "model": "ark-code-latest"},
                ],
                "defaultAgent": "Plan",
                "targetLanguages": ["English"],
            },
        }
    )

    assert config.rewrite.api == RewriteApiConfig()
    serialized = config.to_dict()["rewrite"]
    assert "defaultAgent" not in serialized
    assert "agents" not in serialized
    assert "keepRpcWarm" not in serialized
    assert serialized["targetLanguages"] == ["English"]


def test_config_rejects_invalid_prompt_template_directory() -> None:
    with pytest.raises(TypeError, match="promptTemplates.directory"):
        WellspringConfig.from_dict(
            {"version": 1, "promptTemplates": {"directory": ""}}
        )


def test_config_rejects_unknown_theme() -> None:
    with pytest.raises(ValueError, match="ui.theme"):
        WellspringConfig.from_dict({"version": 1, "ui": {"theme": "unknown"}})


def test_config_migrates_legacy_theme_names() -> None:
    assert (
        WellspringConfig.from_dict({"version": 1, "ui": {"theme": "textual-dark"}}).ui.theme
        == "obsidian-ink"
    )
    assert (
        WellspringConfig.from_dict({"version": 1, "ui": {"theme": "nord"}}).ui.theme
        == "sumi-jade"
    )
    assert (
        WellspringConfig.from_dict({"version": 1, "ui": {"theme": "rose-pine-moon"}}).ui.theme
        == "velvet-plum"
    )


def test_config_rejects_unknown_attachment_path_display() -> None:
    with pytest.raises(ValueError, match="fileSearch.pathDisplay"):
        WellspringConfig.from_dict(
            {"version": 1, "fileSearch": {"pathDisplay": "relative"}}
        )


def test_config_reload_reports_invalid_edits_without_replacing_them(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    invalid = '{"version": 1, "rewrite": '
    path.write_text(invalid, encoding="utf-8")

    with pytest.raises(ValueError):
        ConfigStore(path).reload()

    assert path.read_text(encoding="utf-8") == invalid


def test_open_config_uses_detached_desktop_opener(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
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
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "rewrite": {
                    "agents": [{"provider": "anthropic"}],
                    "targetLanguages": ["English"],
                    "prompt": "missing text placeholder",
                },
            }
        ),
        encoding="utf-8",
    )

    store = ConfigStore(path)
    config = store.load()

    assert config.rewrite.prompt == DEFAULT_REWRITE_PROMPT
    assert store.recovered_path in list(tmp_path.glob("config.broken-*.json"))


def test_legacy_config_is_backed_up_before_api_migration(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    original = json.dumps({"rewrite": {"keepRpcWarm": True, "instructions": "Be concise"}})
    path.write_text(original)
    config = ConfigStore(path).load()
    assert path.with_suffix(".pre-api.json").read_text() == original
    assert config.rewrite.instructions == "Be concise"
    assert json.loads(path.read_text())["rewrite"]["api"]["model"] == "deepseek-flash"
    ConfigStore(path).load()
    assert path.with_suffix(".pre-api.json").read_text() == original
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("api", [
    {"baseUrl": "not a URL"}, {"baseUrl": "http://example.com"},
    {"baseUrl": "https://example.com:invalid"}, {"baseUrl": "https://example.com:99999"},
    {"baseUrl": "https://exa mple.com"},
    {"baseUrl": "https://user:secret@example.com"}, {"baseUrl": "https://example.com?key=x"},
    {"model": ""}, {"apiKey": None}, {"apiKey": "key\nvalue"},
    {"timeoutSeconds": -1}, {"timeoutSeconds": True}, {"timeoutSeconds": float("nan")},
    {"maxOutputTokens": 0}, {"maxOutputTokens": 1.5}, {"maxOutputTokens": True},
])
def test_api_config_rejects_invalid_values(api: dict) -> None:
    with pytest.raises((TypeError, ValueError)):
        RewriteApiConfig.from_dict(api)


@pytest.mark.parametrize("legacy_env", ["DEEPSEEK_API_KEY", "GHOSTWRITER_API_KEY"])
def test_legacy_environment_variable_is_migrated_without_reading_it(
    tmp_path: Path, legacy_env: str
) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"rewrite": {"api": {"apiKeyEnv": legacy_env}}}))
    config = ConfigStore(path).load()
    assert config.rewrite.api.api_key_env == "WELLSPRING_API_KEY"
    assert config.rewrite.api.api_key == ""
    assert legacy_env not in path.read_text()


def test_api_config_round_trip_and_secret_repr() -> None:
    config = RewriteApiConfig.from_dict({
        "baseUrl": "http://localhost:8080/v1/", "apiKey": "test-secret",
    })
    assert config.base_url == "http://localhost:8080/v1"
    assert "test-secret" not in repr(config)
    assert RewriteApiConfig.from_dict(config.to_dict()) == config


def test_file_search_scope_and_priority_settings_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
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
        ),
        encoding="utf-8",
    )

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
