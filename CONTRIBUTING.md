# Contributing

Read [architecture](docs/architecture.md), then [development](docs/development.md). Pi protocol changes also require the [bridge reference](docs/pi-bridge.md).

Keep composition and rewriting independent of delivery integrations. Preserve attachment protection, explicit review, and non-submitting injection. Add tests for visible behavior and migration changes; keep documentation focused on current usage and contracts.

```bash
uv sync --dev
npm ci
./scripts/check
./scripts/build
```

`./scripts/setup` changes the user's command installation and Pi settings. Run it only when installation behavior is being tested. Do not commit credentials or generated artifacts.
