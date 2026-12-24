# Contributing

Read [architecture](docs/architecture.md), then [development](docs/development.md).

Keep composition and rewriting independent of calling CLIs. Preserve attachment protection, explicit review, and non-submitting `$EDITOR` return behavior. Add tests for visible behavior and migration changes; keep documentation focused on current usage and contracts.

```bash
uv sync --dev
./scripts/check
./scripts/build
```

`./scripts/setup` changes the user's command installation and optional harness settings. Run it only when installation behavior is being tested. Do not commit credentials or generated artifacts.
