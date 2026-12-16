import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from chatty.providers import (
  parse_model_spec,
  get_provider,
  OpenRouterProvider,
  OllamaProvider,
  GenericProvider,
)
from chatty.session import ChatbotSession


class TestModelOptionsParsing(unittest.TestCase):

  def test_parse_model_spec_no_options(self):
    model, opts = parse_model_spec("google/gemini-2.5-flash:free")
    self.assertEqual(model, "google/gemini-2.5-flash:free")
    self.assertEqual(opts, {})

  def test_parse_model_spec_multiple_options(self):
    model, opts = parse_model_spec(
      "qwen2.5-coder:7b@reasoning=high:temp=0.2:max_tokens=4096"
    )
    self.assertEqual(model, "qwen2.5-coder:7b")
    self.assertEqual(opts, {
      "reasoning": "high",
      "temp": "0.2",
      "max_tokens": "4096",
    })

  def test_parse_model_spec_whitespace_and_case(self):
    model, opts = parse_model_spec("gpt-5 @ Reasoning=MEDIUM : Temperature = 0.7 ")
    self.assertEqual(model, "gpt-5")
    self.assertEqual(opts, {
      "reasoning": "MEDIUM",
      "temperature": "0.7",
    })

  def test_parse_model_spec_provider_suffix_and_colon_options(self):
    model, opts = parse_model_spec("z-ai/glm-5.3-flash:floor@reasoning=low:temp=3.0")
    self.assertEqual(model, "z-ai/glm-5.3-flash:floor")
    self.assertEqual(opts, {
      "reasoning": "low",
      "temp": "3.0",
    })


class TestProviderOptionResolution(unittest.TestCase):

  def test_openrouter_reasoning_levels(self):
    prov = OpenRouterProvider()

    for level in ("low", "medium", "high"):
      model, kwargs, extra_body = prov.resolve_model_spec(
        f"anthropic/claude-sonnet-4@reasoning={level}"
      )
      self.assertEqual(model, "anthropic/claude-sonnet-4")
      self.assertEqual(kwargs, {})
      self.assertEqual(extra_body, {
        "include_reasoning": True,
        "reasoning": {"effort": level},
      })

    model, kwargs, extra_body = prov.resolve_model_spec(
      "anthropic/claude-sonnet-4@reasoning=off"
    )
    self.assertEqual(model, "anthropic/claude-sonnet-4")
    self.assertEqual(kwargs, {})
    self.assertEqual(extra_body, {
      "reasoning": {"enabled": False},
    })

  def test_openrouter_combined_provider_and_options(self):
    prov = OpenRouterProvider()
    model, kwargs, extra_body = prov.resolve_model_spec(
      "xiaomi/mimo-v2.5:nitro:together@reasoning=high:temp=0.3:max_tokens=2048"
    )
    self.assertEqual(model, "xiaomi/mimo-v2.5:nitro")
    self.assertEqual(kwargs, {
      "temperature": 0.3,
      "max_tokens": 2048,
    })
    self.assertEqual(extra_body, {
      "include_reasoning": True,
      "provider": {
        "order": ["together"],
        "allow_fallbacks": False,
      },
      "reasoning": {"effort": "high"},
    })

  def test_generic_provider_options(self):
    prov = get_provider("openai")
    self.assertIsInstance(prov, GenericProvider)

    model, kwargs, extra_body = prov.resolve_model_spec(
      "o3-mini@reasoning=medium:temperature=0.5:max_tokens=1024"
    )
    self.assertEqual(model, "o3-mini")
    self.assertEqual(kwargs, {
      "reasoning_effort": "medium",
      "temperature": 0.5,
      "max_tokens": 1024,
    })
    self.assertIsNone(extra_body)

    _, kwargs_off, _ = prov.resolve_model_spec("o3-mini@reasoning=off")
    self.assertEqual(kwargs_off, {"reasoning_effort": "none"})

  def test_ollama_provider_options(self):
    prov = OllamaProvider()
    model, kwargs, extra_body = prov.resolve_model_spec(
      "qwen3:8b@reasoning=low:temp=0.1:max_tokens=512"
    )
    self.assertEqual(model, "qwen3")
    self.assertEqual(kwargs, {
      "reasoning_effort": "low",
      "temperature": 0.1,
      "max_tokens": 512,
    })
    self.assertEqual(extra_body, {
      "provider": {
        "order": ["8b"],
        "allow_fallbacks": False,
      }
    })

  def test_invalid_option_values_ignored(self):
    prov = GenericProvider("openai")
    model, kwargs, extra_body = prov.resolve_model_spec(
      "gpt-5@reasoning=extreme:temp=abc:max_tokens=xyz:unknown=1"
    )
    self.assertEqual(model, "gpt-5")
    self.assertEqual(kwargs, {})
    self.assertIsNone(extra_body)


class TestSessionModelSpecIntegration(unittest.TestCase):

  def test_call_model_stream_passes_resolved_kwargs(self):
    old_cwd = os.getcwd()
    try:
      with tempfile.TemporaryDirectory() as sandbox:
        session = ChatbotSession(
          provider="openai",
          model="o3-mini@reasoning=high:temp=0.2:max_tokens=2000",
          sandbox=sandbox,
          headless=True,
        )
        session.client = MagicMock()
        session.client.chat.completions.create.return_value = iter([])

        session.call_model_stream(
          "o3-mini@reasoning=high:temp=0.2:max_tokens=2000",
          [{"role": "user", "content": "hi"}],
        )

        call_kwargs = session.client.chat.completions.create.call_args.kwargs
        self.assertEqual(call_kwargs["model"], "o3-mini")
        self.assertEqual(call_kwargs["reasoning_effort"], "high")
        self.assertEqual(call_kwargs["temperature"], 0.2)
        self.assertEqual(call_kwargs["max_tokens"], 2000)
        self.assertNotIn("extra_body", call_kwargs)
    finally:
      os.chdir(old_cwd)


if __name__ == "__main__":
  unittest.main()
