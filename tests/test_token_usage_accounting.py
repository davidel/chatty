import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import sys

# Ensure src is in python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))

from chatty.session import ChatbotSession


class TestTokenUsageAccounting(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.sandbox_dir = self.enterContext(tempfile.TemporaryDirectory())
    self.session = ChatbotSession(
      provider="openrouter",
      model="z-ai/glm-5.3-flash:batch",
      sandbox=self.sandbox_dir,
      headless=True
    )
    self.session.token_to_char_ratio = 0.25

  def tearDown(self):
    os.chdir(self.old_cwd)

  def test_calculate_tokens_for_message(self):
    # Plain text message with overhead
    msg = {"role": "user", "content": "12345678"}
    # 8 chars * 0.25 = 2 tokens + 12 overhead = 14 tokens
    self.assertEqual(self.session._calculate_tokens_for_message(msg, include_overhead=True), 14)
    self.assertEqual(self.session._calculate_tokens_for_message(msg, include_overhead=False), 2)

    # System message has 0 overhead
    sys_msg = {"role": "system", "content": "12345678"}
    self.assertEqual(self.session._calculate_tokens_for_message(sys_msg, include_overhead=True), 2)

  def test_calculate_completion_tokens_tool_calls_only(self):
    # Assistant message with only tool calls (content is None or empty)
    tool_calls = [{
      "id": "call_12345",
      "type": "function",
      "function": {
        "name": "read_file",
        "arguments": '{"path": "docs/CODE_REVIEW.md", "end_line": 310}'
      }
    }]
    # Previously this yielded 0 tokens. With the fix it must be > 0.
    tokens = self.session._calculate_completion_tokens(
      content="",
      tool_calls=tool_calls
    )
    self.assertGreater(tokens, 10)

  def test_calculate_completion_tokens_with_reasoning(self):
    tool_calls = [{
      "id": "call_999",
      "type": "function",
      "function": {"name": "get_outline", "arguments": '{"path": "test.py"}'}
    }]
    tokens = self.session._calculate_completion_tokens(
      content="Calling outline tool",
      tool_calls=tool_calls,
      extra_fields={"reasoning": "Need to check structure first"}
    )
    tokens_no_reasoning = self.session._calculate_completion_tokens(
      content="Calling outline tool",
      tool_calls=tool_calls
    )
    self.assertGreater(tokens, tokens_no_reasoning)

  def test_supports_and_mark_stream_options(self):
    model_a = "z-ai/glm-5.3-flash:batch"
    model_b = "openai/gpt-4o"

    # Default is supported
    self.assertTrue(self.session.supports_stream_options(model_a))
    self.assertTrue(self.session.supports_stream_options(model_b))

    # Mark model_a unsupported
    self.session.mark_stream_options_unsupported(model_a)

    self.assertFalse(self.session.supports_stream_options(model_a))
    # model_b should still be supported
    self.assertTrue(self.session.supports_stream_options(model_b))

  @patch("chatty.llm.LLMMixin._create_completion")
  def test_stream_options_failure_caches_and_does_not_retry_stream_options(self, mock_create):
    actual_model = "z-ai/glm-5.3-flash"
    self.session.model = actual_model
    self.session.provider = "openrouter"

    # First call with stream_options raises an unsupported param Exception
    call_args_list = []

    def fake_create(**kwargs):
      call_args_list.append(kwargs)
      if "stream_options" in kwargs:
        raise Exception("400: stream_options not supported")
      # Return mock chunk stream
      choice = MagicMock()
      choice.delta.content = "Response from model"
      choice.delta.tool_calls = None
      choice.delta.reasoning = None
      choice.delta.reasoning_content = None
      choice.finish_reason = "stop"
      chunk = MagicMock()
      chunk.usage = None
      chunk.model_extra = {}
      chunk.choices = [choice]
      return [chunk]

    mock_create.side_effect = fake_create

    self.assertTrue(self.session.supports_stream_options(actual_model))

    # Trigger run_llm_cycle
    with patch("chatty.llm.LLMMixin._throttle_request"):
      with patch("chatty.llm.sys.stdin.isatty", return_value=False):
        self.session.run_llm_cycle()

    # First execution attempted with stream_options, then retried without
    self.assertFalse(self.session.supports_stream_options(actual_model))
    self.assertEqual(len(call_args_list), 2)
    self.assertIn("stream_options", call_args_list[0])
    self.assertNotIn("stream_options", call_args_list[1])

    # Second execution should immediately skip stream_options
    call_args_list.clear()
    with patch("chatty.llm.LLMMixin._throttle_request"):
      with patch("chatty.llm.sys.stdin.isatty", return_value=False):
        self.session.run_llm_cycle()

    self.assertEqual(len(call_args_list), 1)
    self.assertNotIn("stream_options", call_args_list[0])

  @patch("chatty.llm.execute_tool", return_value="File content lines 1-100")
  @patch("chatty.llm.LLMMixin._create_completion")
  def test_run_llm_cycle_records_completion_tokens_for_tool_calls_without_usage(self, mock_create, mock_exec):
    actual_model = "z-ai/glm-5.3-flash"
    self.session.model = actual_model
    self.session.provider = "openrouter"

    # Turn 1: model returns tool call, 0 content, 0 reasoning, no usage metadata
    tc_func = SimpleNamespace(name="read_file", arguments='{"path": "docs/CODE_REVIEW.md", "end_line": 310}')
    tc_delta = SimpleNamespace(index=0, id="call_abc123", function=tc_func)

    choice1 = SimpleNamespace(
      delta=SimpleNamespace(
        content="",
        tool_calls=[tc_delta],
        reasoning=None,
        reasoning_content=None,
        reasoning_details=None,
        thought_signature=None,
        model_extra=None
      ),
      finish_reason="tool_calls"
    )
    chunk1 = SimpleNamespace(
      usage=None,
      model_extra={},
      choices=[choice1],
      id="chunk_1",
      model=actual_model,
      system_fingerprint=None
    )

    # Turn 2: model returns final assistant response
    choice2 = SimpleNamespace(
      delta=SimpleNamespace(
        content="I have read the file.",
        tool_calls=None,
        reasoning=None,
        reasoning_content=None,
        reasoning_details=None,
        thought_signature=None,
        model_extra=None
      ),
      finish_reason="stop"
    )
    chunk2 = SimpleNamespace(
      usage=None,
      model_extra={},
      choices=[choice2],
      id="chunk_2",
      model=actual_model,
      system_fingerprint=None
    )

    # After turn 1 executes tool, loop continues to turn 2 and breaks
    mock_create.side_effect = [[chunk1], [chunk2]]

    init_prompt = self.session.cumulative_prompt_tokens
    init_completion = self.session.cumulative_completion_tokens

    with patch("chatty.llm.LLMMixin._throttle_request"):
      with patch("chatty.llm.sys.stdin.isatty", return_value=False):
        self.session.run_llm_cycle()

    # Both prompt and completion tokens must have increased
    self.assertGreater(self.session.cumulative_prompt_tokens, init_prompt)
    self.assertGreater(self.session.cumulative_completion_tokens, init_completion)

    # Check model usage dictionary as well
    usage = self.session.model_usage[actual_model]
    self.assertGreater(usage["prompt_tokens"], 0)
    self.assertGreater(usage["completion_tokens"], 0)


if __name__ == "__main__":
  unittest.main()
