import os
import unittest
from unittest.mock import patch, MagicMock

from core.provider_router import ProviderRouter, ProviderRoute
from core.llm_provider import LLMProvider


class TestProviderRoutingAdversarial(unittest.TestCase):
    def _settings(self, **routing):
        base = {
            "provider": "groq",
            "model": "openai/gpt-oss-20b",
            "fallback_providers": ["nvidia"],
            "fallback_models": ["nvidia/nemotron-3.5-lightning-30b-a3b"],
            "routing": {
                "enabled": True,
                "default_provider": "groq",
                "complex_provider": "bedrock",
                "complex_task_routing": False,
                "vision_provider": "bedrock",
                "vision_routing": False,
                "complexity_threshold": 60,
                "max_cost_per_task_usd": 0.10,
                "fallback_policy": "configured",
            },
        }
        base["routing"].update(routing)
        return {"llm": base}

    def test_simple_request_stays_groq(self):
        router = ProviderRouter(self._settings())
        route = router.select("What time is it?")
        self.assertEqual(route.provider, "groq")
        self.assertLess(route.complexity_score, 60)

    def test_complex_request_does_not_route_without_opt_in(self):
        router = ProviderRouter(self._settings())
        route = router.select("Analyze and compare three architectures, then plan a migration.")
        self.assertEqual(route.provider, "groq")

    def test_complex_routing_opt_in_selects_bedrock_when_available(self):
        router = ProviderRouter(self._settings(complex_task_routing=True, complexity_threshold=10))
        with patch.object(router, "_provider_available", return_value=True):
            route = router.select("Analyze and compare three architectures, then plan a migration.")
        self.assertEqual(route.provider, "bedrock")

    def test_bedrock_unavailable_does_not_silently_fallback(self):
        router = ProviderRouter(self._settings(complex_task_routing=True, complexity_threshold=10))
        with patch.object(router, "_provider_available", return_value=False):
            route = router.select("Analyze and compare three architectures, then plan a migration.")
        self.assertIsNone(route.provider)
        self.assertFalse(route.available)
        self.assertIn("unavailable", route.reason)

    def test_cost_limit_blocks_expensive_routing(self):
        router = ProviderRouter(self._settings(complex_task_routing=True, max_cost_per_task_usd=0.0, complexity_threshold=10))
        with patch.object(router, "_provider_available", return_value=True):
            route = router.select("Analyze and compare three architectures, then plan a migration.")
        self.assertIsNone(route.provider)
        self.assertEqual(route.reason, "cost_limit_exceeded")

    def test_explicit_provider_takes_precedence(self):
        router = ProviderRouter(self._settings())
        with patch.object(router, "_provider_available", return_value=True):
            route = router.select("Hello", preferred_provider="nvidia")
        self.assertEqual(route.provider, "nvidia")

    def test_explicit_unavailable_provider_fails(self):
        router = ProviderRouter(self._settings())
        with patch.object(router, "_provider_available", return_value=False):
            route = router.select("Hello", preferred_provider="bedrock")
        self.assertIsNone(route.provider)
        self.assertIn("unavailable", route.reason)

    def test_vision_routing_disabled_by_default(self):
        router = ProviderRouter(self._settings())
        with patch.object(router, "_provider_available", return_value=True):
            route = router.select("Describe this image.", image_paths=["x.png"])
        self.assertEqual(route.provider, "groq")

    def test_vision_routing_opt_in(self):
        router = ProviderRouter(self._settings(vision_routing=True))
        with patch.object(router, "_provider_available", return_value=True):
            route = router.select("Describe this image.", image_paths=["x.png"])
        self.assertEqual(route.provider, "bedrock")

    def test_route_is_serializable(self):
        router = ProviderRouter(self._settings())
        route = router.select("Hello")
        data = route.to_dict()
        self.assertIn("provider", data)
        self.assertIn("reason", data)
        self.assertIn("complexity_score", data)


class TestProviderRoutingConfig(unittest.TestCase):
    def test_invalid_routing_provider_is_error(self):
        from core.config_loader import validate_startup_config
        import tempfile, pathlib, yaml
        cfg = {
            "llm": {
                "provider": "groq",
                "model": "openai/gpt-oss-20b",
                "routing": {"default_provider": "invalid"},
            }
        }
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "settings.yaml"
            p.write_text(yaml.safe_dump(cfg), encoding="utf-8")
            res = validate_startup_config(p)
        self.assertFalse(res["valid"])
        self.assertTrue(any("Unsupported llm.routing.default_provider" in e for e in res["errors"]))

    def test_invalid_fallback_policy_is_error(self):
        from core.config_loader import validate_startup_config
        import tempfile, pathlib, yaml
        cfg = {
            "llm": {
                "provider": "groq",
                "model": "openai/gpt-oss-20b",
                "routing": {"fallback_policy": "maybe"},
            }
        }
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "settings.yaml"
            p.write_text(yaml.safe_dump(cfg), encoding="utf-8")
            res = validate_startup_config(p)
        self.assertFalse(res["valid"])
        self.assertTrue(any("Unsupported llm.routing.fallback_policy" in e for e in res["errors"]))


if __name__ == "__main__":
    unittest.main()