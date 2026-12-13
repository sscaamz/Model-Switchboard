import unittest

from switchboard.__main__ import resolve_model, validate_config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "server": {},
            "providers": {"local": {"base_url": "http://127.0.0.1:11434/v1"}},
            "models": {"quick": {"provider": "local", "model": "qwen2.5:7b"}},
        }

    def test_resolves_alias_to_provider_and_upstream_model(self):
        config = validate_config(self.config)
        provider, model = resolve_model(config, "quick")
        self.assertEqual(provider["base_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(model, "qwen2.5:7b")

    def test_unknown_alias_raises_key_error(self):
        with self.assertRaises(KeyError):
            resolve_model(self.config, "missing")

    def test_rejects_unknown_provider(self):
        config = {
            "providers": {},
            "models": {"quick": {"provider": "missing", "model": "x"}},
        }
        with self.assertRaisesRegex(ValueError, "unknown provider"):
            validate_config(config)

    def test_rejects_invalid_provider_url(self):
        config = {
            "providers": {"bad": {"base_url": "file:///tmp"}},
            "models": {"quick": {"provider": "bad", "model": "x"}},
        }
        with self.assertRaisesRegex(ValueError, "valid HTTP"):
            validate_config(config)


if __name__ == "__main__":
    unittest.main()
