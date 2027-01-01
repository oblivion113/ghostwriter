from __future__ import annotations

from pathlib import Path

from wellspring.library import (
    PromptTemplate,
    discover_local_skills,
    expand_prompt_references,
    load_prompt_templates,
    parse_frontmatter,
)


def test_parse_frontmatter_handles_multiline_and_quoted_scalars() -> None:
    raw = (
        "\ufeff---\r\n"
        'name: "demo-skill"\r\n'
        "description: >\r\n"
        "  First line\r\n"
        "  second line\r\n"
        "ignored: value\r\n"
        "---\r\n"
        "Body text\r\n"
    )
    parsed = parse_frontmatter(raw, {"name", "description"})
    assert parsed is not None
    values, header, body = parsed
    assert values == {"name": "demo-skill", "description": "First line second line"}
    assert "ignored: value" in header
    assert body == "Body text"


def test_loads_named_frontmatter_and_preserves_body_line_breaks(tmp_path: Path) -> None:
    template_path = tmp_path / "review.md"
    template_path.write_text(
        "---\r\nname: review\r\ndescription: Review staged changes\r\n---\r\n"
        "Review this literally: $1.\r\n\r\n- Bugs\r\n- Security\r\n",
        encoding="utf-8",
    )

    assert load_prompt_templates(tmp_path) == [
        PromptTemplate(
            name="review",
            description="Review staged changes",
            content="Review this literally: $1.\n\n- Bugs\n- Security",
            path=template_path,
            frontmatter="name: review\ndescription: Review staged changes",
        )
    ]


def test_template_discovery_is_non_recursive_and_requires_a_valid_name(
    tmp_path: Path,
) -> None:
    (tmp_path / "plain.md").write_text(
        "---\nname: explain\ndescription: Explain code\n---\nExplain this code.",
        encoding="utf-8",
    )
    (tmp_path / "missing-name.md").write_text(
        "---\ndescription: Missing a name\n---\nIgnored",
        encoding="utf-8",
    )
    (tmp_path / "empty-description.md").write_text(
        "---\nname: concise\ndescription:\n---\nKeep it short.",
        encoding="utf-8",
    )
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "ignored.md").write_text(
        "---\nname: ignored\ndescription: Nested\n---\nIgnored",
        encoding="utf-8",
    )

    templates = load_prompt_templates(tmp_path)

    assert [template.name for template in templates] == ["concise", "explain"]
    assert templates[0].description == ""


def test_expands_multiple_prompt_references_in_place(tmp_path: Path) -> None:
    templates = [
        PromptTemplate("first", "First", "Line one\nLine two", tmp_path / "first.md"),
        PromptTemplate("second", "Second", "Tail", tmp_path / "second.md"),
    ]

    expanded, missing = expand_prompt_references(
        "Before /prompt:first between /prompt:second after",
        templates,
    )

    assert missing == ()
    assert expanded == "Before Line one\nLine two between Tail after"


def test_missing_reference_prevents_partial_expansion(tmp_path: Path) -> None:
    template = PromptTemplate("known", "Known", "Expanded", tmp_path / "known.md")
    original = "/prompt:known and /prompt:missing"

    expanded, missing = expand_prompt_references(original, [template])

    assert expanded == original
    assert missing == ("missing",)


def test_discover_local_skills_prefers_nearest_project_and_deduplicates_symlinks(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    nested = repo / "packages" / "sub"
    global_dir = tmp_path / "global"
    linked_dir = tmp_path / "linked"
    (repo / ".git").mkdir(parents=True)
    nested.mkdir(parents=True)
    linked_dir.mkdir()

    for path, body in (
        (
            nested / ".claude/skills/shared/SKILL.md",
            "---\nname: shared\ndescription: Local override\ndisable-model-invocation: true\n---\n",
        ),
        (
            repo / ".agents/skills/shared/SKILL.md",
            "---\nname: shared\ndescription: Repo copy\n---\n",
        ),
        (
            global_dir / "hidden/SKILL.md",
            "---\ndescription: Folder-named\nuser-invocable: false\n---\n",
        ),
        (
            global_dir / "extra/SKILL.md",
            "---\nname: extra\ndescription: Global skill\n---\n",
        ),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    (linked_dir / "extra").symlink_to(global_dir / "extra")

    skills = discover_local_skills(nested, global_dirs=(linked_dir, global_dir))
    by_name = {skill.name: skill for skill in skills}

    assert list(by_name) == ["shared", "extra", "hidden"]
    assert by_name["shared"].scope == "Project"
    assert by_name["shared"].description == "Local override"
    assert by_name["shared"].user_invocable is True
    assert by_name["shared"].model_invocable is False
    assert by_name["hidden"].user_invocable is False
    assert by_name["extra"].scope == "Global"
