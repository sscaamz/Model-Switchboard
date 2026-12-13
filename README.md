# Model Switchboard

A small, self-hosted gateway that lets applications keep one API endpoint while you change AI providers and models behind it.

Use the same OpenAI-compatible `/v1/chat/completions` URL with Ollama, LM Studio, vLLM, OpenAI-compatible hosted services, or any other compatible server. Your app configuration stays put; the provider choice lives in one TOML file.

## Features

- OpenAI-compatible chat completions endpoint
- Model aliases mapped to different upstream model IDs
- Multiple providers in one configuration
- Streaming response passthrough (SSE)
- Optional gateway API-key protection
- Environment-variable secrets; no keys stored in the config
- Localhost-only by default, with explicit opt-in for remote binding
- Python standard library only

## Requirements

Python 3.11 or newer.

## Quick start

```sh
git clone https://github.com/sscaamz/hello-world.git
cd hello-world
cp config.example.toml config.toml
python -m switchboard --config config.toml
```

Point an OpenAI-compatible client at `http://127.0.0.1:8787/v1` and use the alias `local` as its model name.

## Configuration

See [config.example.toml](config.example.toml). Providers define a `base_url`, optional `api_key_env`, and optional `default_model`. Model aliases in `[models]` point to a provider and upstream model ID.

For hosted providers, store the key in an environment variable and reference its name with `api_key_env`. To protect the gateway itself, set `gateway_api_key_env` and export that variable before starting the server.

## API

- `GET /health` — health check
- `GET /v1/models` — configured model aliases
- `POST /v1/chat/completions` — forwards chat completions

The request's `model` must match a configured alias. The gateway replaces it with the upstream model ID and passes other request fields through unchanged.

## Safety

The server binds to `127.0.0.1` by default. Do not expose it to a network unless you understand the risks and configure authentication. Use `--allow-remote` to permit a non-loopback bind address. Use HTTPS or a trusted reverse proxy across untrusted networks.

Provider credentials are read from environment variables and are never returned by the API. Prompts, completions, and authorization headers are not logged.

## Tests

```sh
python -m unittest discover -s tests -v
```

## License

MIT. See [LICENSE](LICENSE).
