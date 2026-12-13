from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    config.setdefault("server", {})
    config.setdefault("providers", {})
    config.setdefault("models", {})
    if not config["models"]:
        raise ValueError("Configure at least one model alias.")
    for alias, entry in config["models"].items():
        provider_name = entry.get("provider")
        if provider_name not in config["providers"]:
            raise ValueError(f"Model alias {alias!r} refers to unknown provider {provider_name!r}.")
        if not entry.get("model"):
            raise ValueError(f"Model alias {alias!r} needs a model value.")
        base_url = config["providers"][provider_name].get("base_url", "")
        parsed = urlsplit(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Provider {provider_name!r} needs a valid HTTP(S) base_url.")
    if not config["providers"]:
        raise ValueError("Configure at least one provider.")
    return config


def load_config(path: str) -> dict[str, Any]:
    with open(path, "rb") as handle:
        return validate_config(tomllib.load(handle))


def resolve_model(config: dict[str, Any], alias: str) -> tuple[dict[str, Any], str]:
    entry = config["models"].get(alias)
    if entry is None:
        raise KeyError(alias)
    return config["providers"][entry["provider"]], entry["model"]


def env_value(name: str | None) -> str | None:
    return os.environ.get(name) if name else None


def make_handler(config: dict[str, Any]) -> type[BaseHTTPRequestHandler]:
    server_config = config["server"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "ModelSwitchboard/0.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

        def send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def authorized(self) -> bool:
            key_name = server_config.get("gateway_api_key_env")
            if not key_name:
                return True
            expected = env_value(key_name)
            return bool(expected) and self.headers.get("Authorization", "") == f"Bearer {expected}"

        def do_GET(self) -> None:
            if self.path == "/health":
                self.send_json(200, {"status": "ok"})
                return
            if self.path == "/v1/models":
                if not self.authorized():
                    self.send_json(401, {"error": {"message": "Unauthorized", "type": "authentication_error"}})
                    return
                models = [
                    {"id": alias, "object": "model", "owned_by": "model-switchboard"}
                    for alias in sorted(config["models"])
                ]
                self.send_json(200, {"object": "list", "data": models})
                return
            self.send_json(404, {"error": {"message": "Not found", "type": "not_found"}})

        def do_POST(self) -> None:
            if self.path != "/v1/chat/completions":
                self.send_json(404, {"error": {"message": "Not found", "type": "not_found"}})
                return
            if not self.authorized():
                self.send_json(401, {"error": {"message": "Unauthorized", "type": "authentication_error"}})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 20 * 1024 * 1024:
                    self.send_json(413, {"error": {"message": "Request body must be between 1 byte and 20 MiB.", "type": "invalid_request_error"}})
                    return
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError("JSON body must be an object.")
                alias = payload.get("model")
                if not isinstance(alias, str):
                    raise ValueError("A model alias is required.")
                provider, upstream_model = resolve_model(config, alias)
                payload["model"] = upstream_model
                base_url = provider["base_url"].rstrip("/")
                headers = {"Content-Type": "application/json", "Accept": self.headers.get("Accept", "application/json")}
                api_key_name = provider.get("api_key_env")
                api_key = env_value(api_key_name)
                if api_key_name and not api_key:
                    raise ValueError(f"Environment variable {api_key_name!r} is not set.")
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                request = urllib.request.Request(
                    base_url + "/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=600) as response:
                    self.send_response(response.status)
                    self.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    while True:
                        chunk = response.read1(65536) if hasattr(response, "read1") else response.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
            except KeyError as exc:
                self.send_json(400, {"error": {"message": f"Unknown model alias: {exc.args[0]}", "type": "invalid_request_error"}})
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
                self.send_json(400, {"error": {"message": str(exc), "type": "invalid_request_error"}})
            except urllib.error.HTTPError as exc:
                detail = exc.read(1024 * 1024).decode("utf-8", errors="replace")
                self.send_json(exc.code, {"error": {"message": detail or str(exc.reason), "type": "upstream_error"}})
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                self.send_json(502, {"error": {"message": str(exc), "type": "upstream_error"}})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="A provider-neutral OpenAI-compatible AI gateway.")
    parser.add_argument("--config", default="config.toml", help="Path to the TOML configuration file.")
    parser.add_argument("--allow-remote", action="store_true", help="Allow binding to a non-loopback address.")
    args = parser.parse_args()
    try:
        config = load_config(str(Path(args.config).expanduser()))
    except (OSError, tomllib.TOMLDecodeError, ValueError) as exc:
        parser.error(str(exc))
    host = config["server"].get("host", "127.0.0.1")
    port = int(config["server"].get("port", 8787))
    if host not in ("127.0.0.1", "localhost", "::1") and not args.allow_remote:
        parser.error("Refusing non-loopback bind. Pass --allow-remote only after securing the network.")
    key_name = config["server"].get("gateway_api_key_env")
    if key_name and not env_value(key_name):
        parser.error(f"Gateway API key environment variable {key_name!r} is not set.")
    server = ThreadingHTTPServer((host, port), make_handler(config))
    print(f"Model Switchboard listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
