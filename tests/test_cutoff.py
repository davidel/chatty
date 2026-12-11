import os
import shutil
import tempfile
import unittest
import unittest.mock
import sys

# Ensure src is in python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))

from chatty.tools import (
    tool_list_dir,
    tool_read_file,
    tool_search_grep
)
from chatty.utils import (
    tool_fetch_url,
    truncate_output,
    truncate_thinking_by_line
)
from chatty.session import ChatbotSession

class TestCutoffs(unittest.TestCase):
  def setUp(self):
    self.old_cwd = os.getcwd()
    self.sandbox_dir = self.enterContext(tempfile.TemporaryDirectory())

  def tearDown(self):
    os.chdir(self.old_cwd)

  def test_truncate_output(self):
      text = "abcdefghij"
      # max_chars=4 -> half is 2, first 2 + middle notice + last 2
      truncated = truncate_output(text, max_chars=4)
      self.assertTrue(truncated.startswith("ab"))
      self.assertTrue(truncated.endswith("ij"))
      self.assertIn("TRUNCATED", truncated)

      # Should not truncate if length <= max_chars
      self.assertEqual(truncate_output(text, max_chars=20), text)

  def test_truncate_thinking_by_line(self):
    # 1. No truncation if short
    text = "Hello\nworld"
    self.assertEqual(truncate_thinking_by_line(text, 100), text)

    # 2. Truncation aligns to newline
    text = "line 1\nline 2\nline 3"
    truncated = truncate_thinking_by_line(text, 2)
    self.assertIn("truncated", truncated.lower())
    self.assertTrue(truncated.endswith("line 3"))
    self.assertNotIn("line 2", truncated)

    # 3. Truncation with multi-line text
    text = "line 1\nline 2\nline 3\nline 4"
    truncated = truncate_thinking_by_line(text, 3)
    self.assertIn("truncated", truncated.lower())
    self.assertTrue(truncated.endswith("line 4"))
    self.assertNotIn("line 2", truncated)

  def test_tool_list_dir_limit(self):
      # Create 3 files
      for i in range(3):
          with open(os.path.join(self.sandbox_dir, f"file_{i}.txt"), "w") as f:
              f.write("content")

      # list with limit 2
      res = tool_list_dir(self.sandbox_dir, ".", max_items=2)
      self.assertIn("WARNING: Directory listing truncated", res)
      self.assertIn("file_0.txt", res)
      self.assertIn("file_1.txt", res)
      self.assertNotIn("file_2.txt", res)

  def test_tool_read_file_limit(self):
      filepath = os.path.join(self.sandbox_dir, "large.txt")
      content = "a" * 100
      with open(filepath, "w") as f:
          f.write(content)

      # read with limit 40
      res = tool_read_file(self.sandbox_dir, "large.txt", max_chars=40)
      self.assertIn("WARNING: File 'large.txt' is too large", res)
      self.assertEqual(res[:40], "a" * 40)

  def test_tool_read_file_line_numbers(self):
      filepath = os.path.join(self.sandbox_dir, "test.txt")
      content = "line one\nline two\nline three\n"
      with open(filepath, "w") as f:
          f.write(content)

      res = tool_read_file(self.sandbox_dir, "test.txt", start_line=2, end_line=3, line_numbers=True)
      self.assertEqual(res, "2: line two\n3: line three\n")

  def test_tool_search_grep_limit(self):
      # Create a file with multiple matches
      filepath = os.path.join(self.sandbox_dir, "grep.txt")
      with open(filepath, "w") as f:
          f.write("apple\nbanana\napple\ncherry\napple\n")

      res = tool_search_grep(self.sandbox_dir, "apple", ".", max_results=2)
      self.assertIn("WARNING: Search results truncated to 2 matches", res)
      # Should contain 2 matches
      occurrences = res.count("grep.txt:")
      self.assertEqual(occurrences, 2)

  def test_prune_history_compression(self):
      # Initialize a mockup ChatbotSession
      session = ChatbotSession(
          provider="ollama",
          model="mock-model",
          context_size=10000,
          sandbox=self.sandbox_dir,
          max_history_tool_chars=50,
          history_keep_messages=2
      )

      # Add messages: system message is generated. Let's add tool output
      # Msg -1: assistant message defining call_1
      session.messages.append({
          "role": "assistant",
          "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "test_tool", "arguments": "{}"}}]
      })
      # Msg 0: tool call (historical) -> large output
      session.messages.append({
          "role": "tool",
          "tool_call_id": "call_1",
          "name": "test_tool",
          "content": "x" * 200
      })
      # Msg 1: assistant message defining call_2
      session.messages.append({
          "role": "assistant",
          "tool_calls": [{"id": "call_2", "type": "function", "function": {"name": "another_tool", "arguments": "{}"}}]
      })
      # Msg 2: tool message (active, inside history_keep_messages window of 2)
      session.messages.append({
          "role": "tool",
          "tool_call_id": "call_2",
          "name": "another_tool",
          "content": "y" * 200
      })

      # Prune history
      active_msgs = session.prune_history()

      # Find the first tool message in active_msgs (which corresponds to Msg 0)
      msg0_pruned = None
      msg2_pruned = None
      for m in active_msgs:
          if m.get("tool_call_id") == "call_1":
              msg0_pruned = m
          elif m.get("tool_call_id") == "call_2":
              msg2_pruned = m

      self.assertIsNotNone(msg0_pruned)
      self.assertIsNotNone(msg2_pruned)

      # Msg 0 (historical tool output) should be compressed/truncated
      self.assertIn("TRUNCATED", msg0_pruned["content"])
      self.assertLess(len(msg0_pruned["content"]), 200)

      # Msg 2 (within active keep window of last 2 messages) should remain raw/untruncated
      self.assertEqual(msg2_pruned["content"], "y" * 200)

  def test_openrouter_prompt_caching(self):
      # 1. Test that static_skills is enabled by default for openrouter, and disabled for ollama
      session_or = ChatbotSession(
          provider="openrouter",
          model="mock-model",
          context_size=10000,
          sandbox=self.sandbox_dir,
          prompt_caching=True
      )
      self.assertTrue(session_or.static_skills)

      session_ol = ChatbotSession(
          provider="ollama",
          model="mock-model",
          context_size=10000,
          sandbox=self.sandbox_dir
      )
      self.assertFalse(session_ol.static_skills)

      # 2. Test that system prompt and active messages contain cache_control when provider is openrouter
      session_or.messages.append({"role": "user", "content": "hello"})
      session_or.messages.append({"role": "assistant", "content": "hi there"})
      session_or.messages.append({"role": "user", "content": "how are you?"})

      active_msgs = session_or.prune_history()

      # System message (first element) should have cache_control
      self.assertEqual(active_msgs[0]["role"], "system")
      self.assertEqual(active_msgs[0].get("cache_control"), {"type": "ephemeral"})

      # Last two messages should have cache_control
      self.assertEqual(active_msgs[-1]["role"], "user")
      self.assertEqual(active_msgs[-1].get("cache_control"), {"type": "ephemeral"})

      self.assertEqual(active_msgs[-2]["role"], "assistant")
      self.assertEqual(active_msgs[-2].get("cache_control"), {"type": "ephemeral"})

      # 3. Test that get_tools returns tools schema annotated with cache_control for openrouter
      tools = session_or.get_tools()
      self.assertIsNotNone(tools)
      self.assertEqual(tools[-1].get("cache_control"), {"type": "ephemeral"})

      # Ollama should NOT have cache_control on anything
      session_ol.messages.append({"role": "user", "content": "hello"})
      active_msgs_ol = session_ol.prune_history()
      self.assertNotIn("cache_control", active_msgs_ol[0])
      self.assertNotIn("cache_control", active_msgs_ol[-1])

      tools_ol = session_ol.get_tools()
      if tools_ol:
          self.assertNotIn("cache_control", tools_ol[-1])

  def test_session_logging(self):
      import logging
      log_filepath = os.path.join(self.sandbox_dir, "test_chatty.log")

      # Manually configure a file handler for the 'chatty' logger
      chatty_logger = logging.getLogger("chatty")
      chatty_logger.setLevel(logging.INFO)
      handler = logging.FileHandler(log_filepath, encoding="utf-8")
      handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
      chatty_logger.addHandler(handler)

      try:
          # Instantiate session, which should write logs
          session = ChatbotSession(
              provider="ollama",
              model="mock-model-logging",
              context_size=10000,
              sandbox=self.sandbox_dir
          )

          # Close handler to flush contents to disk
          handler.close()

          # Verify log file exists and contains initialization info
          self.assertTrue(os.path.exists(log_filepath))
          with open(log_filepath, "r") as f:
              log_content = f.read()
          self.assertIn("ChatbotSession initialized", log_content)
          self.assertIn("mock-model-logging", log_content)
      finally:
          chatty_logger.removeHandler(handler)

  def test_loop_status_bar(self):
      session = ChatbotSession(
          provider="ollama",
          model="mock-model",
          context_size=10000,
          sandbox=self.sandbox_dir,
          max_loops=20
      )
      self.assertEqual(session.current_loop, 0)
      from rich.console import Console
      c = Console(width=200, record=True)
      c.print(session.get_rich_status_bar())
      rendered = c.export_text()
      rendered_clean = rendered.replace("\n", "").replace(" ", "")
      self.assertIn("Loops:0/20", rendered_clean)


class TestReasoningAccumulation(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.sandbox_dir = self.enterContext(tempfile.TemporaryDirectory())

  def tearDown(self):
    os.chdir(self.old_cwd)

  def test_reasoning_accumulation(self):
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="google/gemini-2.5-flash",
      context_size=10000,
      sandbox=self.sandbox_dir
    )

    class MockDelta:
      def __init__(self, content=None, tool_calls=None, reasoning=None, thought_signature=None):
        self.content = content
        self.tool_calls = tool_calls
        self.reasoning = reasoning
        self.thought_signature = thought_signature

    class MockChoice:
      def __init__(self, delta):
        self.delta = delta

    class MockChunk:
      def __init__(self, choices):
        self.choices = choices

    mock_chunks = [
      MockChunk([MockChoice(MockDelta(reasoning="Thinking... "))]),
      MockChunk([MockChoice(MockDelta(reasoning="Indeed. ", thought_signature="sig123"))]),
      MockChunk([MockChoice(MockDelta(content="Hello!"))])
    ]

    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = mock_chunks

    session.run_llm_cycle()

    last_msg = session.messages[-1]
    self.assertEqual(last_msg["role"], "assistant")
    self.assertEqual(last_msg["content"], "Hello!")
    self.assertEqual(last_msg["reasoning"], "Thinking... Indeed. ")
    self.assertEqual(last_msg["thought_signature"], "sig123")

  def test_reasoning_accumulation_ollama(self):
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="ollama",
      model="qwen2.5-coder:7b",
      context_size=10000,
      sandbox=self.sandbox_dir
    )

    class MockDelta:
      def __init__(self, content=None, tool_calls=None, reasoning=None, thought_signature=None):
        self.content = content
        self.tool_calls = tool_calls
        self.reasoning = reasoning
        self.thought_signature = thought_signature

    class MockChoice:
      def __init__(self, delta):
        self.delta = delta

    class MockChunk:
      def __init__(self, choices):
        self.choices = choices

    mock_chunks = [
      MockChunk([MockChoice(MockDelta(reasoning="Thinking... "))]),
      MockChunk([MockChoice(MockDelta(reasoning="Indeed. ", thought_signature="sig123"))]),
      MockChunk([MockChoice(MockDelta(content="Hello!"))])
    ]

    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = mock_chunks

    session.run_llm_cycle()

    last_msg = session.messages[-1]
    self.assertEqual(last_msg["role"], "assistant")
    self.assertEqual(last_msg["content"], "Hello!")
    self.assertEqual(last_msg["reasoning"], "Thinking... Indeed. ")
    self.assertEqual(last_msg["thought_signature"], "sig123")

    # Verify that when pruning history (preparing payload for next turn),
    # the reasoning fields are stripped for Ollama
    pruned = session.prune_history(log=False)
    pruned_msg = pruned[-1]
    self.assertEqual(pruned_msg["role"], "assistant")
    self.assertEqual(pruned_msg["content"], "Hello!")
    self.assertNotIn("reasoning", pruned_msg)
    self.assertNotIn("thought_signature", pruned_msg)

  def test_reasoning_accumulation_openrouter_non_gemini(self):
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="gpt-luna-pro",
      context_size=10000,
      sandbox=self.sandbox_dir
    )

    class MockDelta:
      def __init__(self, content=None, tool_calls=None, reasoning=None, thought_signature=None):
        self.content = content
        self.tool_calls = tool_calls
        self.reasoning = reasoning
        self.thought_signature = thought_signature

    class MockChoice:
      def __init__(self, delta):
        self.delta = delta

    class MockChunk:
      def __init__(self, choices):
        self.choices = choices

    mock_chunks = [
      MockChunk([MockChoice(MockDelta(reasoning="Thinking... "))]),
      MockChunk([MockChoice(MockDelta(reasoning="Indeed. ", thought_signature="sig123"))]),
      MockChunk([MockChoice(MockDelta(content="Hello!"))])
    ]

    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = mock_chunks

    session.run_llm_cycle()

    last_msg = session.messages[-1]
    self.assertEqual(last_msg["role"], "assistant")
    self.assertEqual(last_msg["content"], "Hello!")
    self.assertEqual(last_msg["reasoning"], "Thinking... Indeed. ")
    self.assertEqual(last_msg["thought_signature"], "sig123")

    # Verify that when pruning history (preparing payload for next turn),
    # verbose reasoning fields are stripped for OpenRouter, but thought_signature is kept
    pruned = session.prune_history(log=False)
    pruned_msg = pruned[-1]
    self.assertEqual(pruned_msg["role"], "assistant")
    self.assertEqual(pruned_msg["content"], "Hello!")
    self.assertNotIn("reasoning", pruned_msg)
    self.assertIn("thought_signature", pruned_msg)

  def test_cumulative_token_tracking(self):
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="google/gemini-2.5-flash",
      context_size=10000,
      sandbox=self.sandbox_dir
    )

    class MockUsage:
      def __init__(self, prompt_tokens=150, completion_tokens=50):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.total_tokens = prompt_tokens + completion_tokens

    class MockDelta:
      def __init__(self, content=None):
        self.content = content
        self.tool_calls = None

    class MockChoice:
      def __init__(self, delta):
        self.delta = delta

    class MockChunk:
      def __init__(self, choices, usage=None):
        self.choices = choices
        self.usage = usage

    mock_usage = MockUsage()
    mock_chunks = [
      MockChunk([MockChoice(MockDelta(content="Hello!"))], usage=mock_usage)
    ]

    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = mock_chunks

    self.assertEqual(session.cumulative_prompt_tokens, 0)
    self.assertEqual(session.cumulative_completion_tokens, 0)

    session.run_llm_cycle()

    self.assertEqual(session.cumulative_prompt_tokens, 150)
    self.assertEqual(session.cumulative_completion_tokens, 50)

  def test_console_printing_on_stream_completion(self):
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="ollama",
      model="qwen2.5-coder:7b",
      context_size=10000,
      sandbox=self.sandbox_dir
    )

    class MockDelta:
      def __init__(self, content=None, tool_calls=None, reasoning=None, thought_signature=None):
        self.content = content
        self.tool_calls = tool_calls
        self.reasoning = reasoning
        self.thought_signature = thought_signature

    class MockChoice:
      def __init__(self, delta):
        self.delta = delta

    class MockChunk:
      def __init__(self, choices):
        self.choices = choices

    # Test case 1: Successful stream with content
    mock_chunks_success = [
      MockChunk([MockChoice(MockDelta(reasoning="Thinking... "))]),
      MockChunk([MockChoice(MockDelta(content="Hello!"))])
    ]
    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = mock_chunks_success

    with mock.patch("chatty.session.console.print") as mock_print:
      session.run_llm_cycle()
      mock_print.assert_called()
      called_with_group = False
      for call in mock_print.call_args_list:
        args, kwargs = call
        if args and not isinstance(args[0], str):
          called_with_group = True
      self.assertTrue(called_with_group)

    # Test case 2: Empty stream
    session.client.chat.completions.create.return_value = []
    with mock.patch("chatty.session.console.print") as mock_print:
      with mock.patch("time.sleep"):
        session.run_llm_cycle()
      for call in mock_print.call_args_list:
        args, kwargs = call
        if args and not isinstance(args[0], str):
          obj = args[0]
          if hasattr(obj, "title") and obj.title == "Assistant":
            self.fail("Should not print Assistant panel for empty response")

    # Test case 3: Stream with content followed by tool calls
    mock_tool_call = mock.Mock()
    mock_tool_call.index = 0
    mock_tool_call.id = "call_123"
    mock_tool_call.function = mock.Mock()
    mock_tool_call.function.name = "execute_command"
    mock_tool_call.function.arguments = '{"command": "echo"}'

    mock_chunks_tool = [
      MockChunk([MockChoice(MockDelta(reasoning="Thinking about running a command... "))]),
      MockChunk([MockChoice(MockDelta(content="Let's run a tool."))]),
      MockChunk([MockChoice(MockDelta(tool_calls=[mock_tool_call]))])
    ]
    session.client.chat.completions.create.return_value = mock_chunks_tool

    # Mock execute_tool to return a dummy result
    with mock.patch("chatty.session.execute_tool", return_value="done"):
      with mock.patch("chatty.session.console.print") as mock_print:
        with mock.patch("time.sleep"):
          session.run_llm_cycle()
        
        # Check that we printed the assistant/thinking group
        printed_assistant_group = False
        for call in mock_print.call_args_list:
          args, kwargs = call
          if args and not isinstance(args[0], str):
            obj = args[0]
            # It should be a Group containing panels
            if hasattr(obj, "renderables"):
              # Let's inspect the titles in the group
              titles = [getattr(r, "title", None) for r in obj.renderables]
              if "Thinking" in titles and "Assistant" in titles:
                printed_assistant_group = True
        self.assertTrue(printed_assistant_group, "Should print Assistant and Thinking panels group even when followed by tool calls")


class TestToolResultJsonWrapping(unittest.TestCase):
  def setUp(self):
    self.old_cwd = os.getcwd()
    self.sandbox_dir = self.enterContext(tempfile.TemporaryDirectory())

  def tearDown(self):
    os.chdir(self.old_cwd)

  def test_tool_result_json_wrapping(self):
    import unittest.mock as mock
    import json
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="google/gemini-2.5-flash",
      context_size=10000,
      sandbox=self.sandbox_dir,
      max_loops=2
    )

    class MockFunction:
      def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments

    class MockToolCall:
      def __init__(self, id, function):
        self.id = id
        self.function = function
        self.index = 0

    class MockDelta:
      def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls

    class MockChoice:
      def __init__(self, delta):
        self.delta = delta
        self.finish_reason = "tool_calls"

    class MockChunk:
      def __init__(self, choices):
        self.choices = choices

    mock_tool_call = MockToolCall(
      id="call_read_file_test",
      function=MockFunction(name="read_file", arguments='{"path": "test.txt"}')
    )

    # Create the file first so read_file succeeds
    filepath = os.path.join(self.sandbox_dir, "test.txt")
    with open(filepath, "w") as f:
      f.write("module fp_sub {\n  assign x = 1;\n}")

    mock_chunks = [
      MockChunk([MockChoice(MockDelta(tool_calls=[mock_tool_call]))])
    ]

    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = mock_chunks

    mock_chunks_second = [
      MockChunk([MockChoice(MockDelta(content="Done!"))])
    ]

    # Make create return different values on sequential calls
    session.client.chat.completions.create.side_effect = [mock_chunks, mock_chunks_second]

    session.run_llm_cycle()

    tool_msgs = [m for m in session.messages if m.get("role") == "tool"]
    self.assertEqual(len(tool_msgs), 1)
    tool_msg = tool_msgs[0]
    self.assertEqual(tool_msg["name"], "read_file")
    self.assertEqual(tool_msg["tool_call_id"], "call_read_file_test")

    # The content must be stored as raw sanitized text and NOT double-JSON-encoded
    self.assertIsInstance(tool_msg["content"], str)
    self.assertIn("module fp_sub", tool_msg["content"])
    self.assertNotIn('{"output":', tool_msg["content"])


class TestAutoContinuation(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.sandbox_dir = self.enterContext(tempfile.TemporaryDirectory())

  def tearDown(self):
    os.chdir(self.old_cwd)

  def test_auto_continuation_on_length_limit(self):
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="google/gemini-2.5-flash",
      context_size=10000,
      sandbox=self.sandbox_dir
    )

    class MockDelta:

      def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls

    class MockChoice:

      def __init__(self, delta, finish_reason=None):
        self.delta = delta
        self.finish_reason = finish_reason

    class MockChunk:

      def __init__(self, choices):
        self.choices = choices

    mock_chunks_first = [
      MockChunk([MockChoice(MockDelta(content="I am doing the task "), finish_reason="length")])
    ]
    mock_chunks_second = [
      MockChunk([MockChoice(MockDelta(content="and it is completed."), finish_reason="stop")])
    ]

    session.client = mock.Mock()
    session.client.chat.completions.create.side_effect = [mock_chunks_first, mock_chunks_second]

    session.run_llm_cycle()

    assistant_msgs = [m for m in session.messages if m.get("role") == "assistant"]
    self.assertEqual(len(assistant_msgs), 2)
    self.assertEqual(assistant_msgs[0]["content"], "I am doing the task ")
    self.assertEqual(assistant_msgs[1]["content"], "and it is completed.")


class TestUrlCaching(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.sandbox_dir = self.enterContext(tempfile.TemporaryDirectory())

  def tearDown(self):
    os.chdir(self.old_cwd)

  @unittest.mock.patch('requests.get')
  def test_tool_fetch_url_caching(self, mock_get):
    import unittest.mock as mock
    mock_response = mock.Mock()
    mock_response.status_code = 200
    mock_response.text = "<html><body>" + ("a" * 100) + "</body></html>"
    mock_get.return_value = mock_response

    # Fetch URL with max_chars = 10, sandbox_path = self.sandbox_dir
    res = tool_fetch_url("https://example.com/some/path", max_chars=10, sandbox_path=self.sandbox_dir)

    # Check warning and cache path in result
    self.assertIn("WARNING: URL content truncated", res)
    self.assertIn("Full content cached in sandbox at:", res)

    # Verify the file actually exists inside sandbox_dir under .url_cache
    cache_dir = os.path.join(self.sandbox_dir, ".url_cache")
    self.assertTrue(os.path.exists(cache_dir))

    # Verify the cached file contains the full cleaned text
    files = os.listdir(cache_dir)
    self.assertEqual(len(files), 1)
    with open(os.path.join(cache_dir, files[0]), 'r', encoding='utf-8') as f:
      content = f.read()
      self.assertEqual(content, "a" * 100)

    # Test cleaning up
    from chatty.runner import cleanup_resources
    cleanup_resources({}, self.sandbox_dir)
    self.assertFalse(os.path.exists(cache_dir))

  def test_session_context_manager_cleanup(self):
    # Initialize session as a context manager
    with ChatbotSession(
      provider="ollama",
      model="mock-model",
      context_size=1000,
      sandbox=self.sandbox_dir
    ) as session:
      # Simulate a cached URL file
      cache_dir = os.path.join(self.sandbox_dir, ".url_cache")
      os.makedirs(cache_dir, exist_ok=True)
      with open(os.path.join(cache_dir, "test.txt"), "w") as f:
        f.write("content")
      self.assertTrue(os.path.exists(cache_dir))

    # After exiting context block, the directory should be cleaned up automatically
    self.assertFalse(os.path.exists(cache_dir))

  def test_dynamic_token_ratio_estimation(self):
    import json
    import tempfile
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="mock-model",
      context_size=1000,
      sandbox=self.sandbox_dir
    )

    # 1. Check initial state
    self.assertEqual(session.token_to_char_ratio, 0.25)
    self.assertEqual(session.count_tokens_estimate("hello world"), 2)

    # 2. Simulate run_llm_cycle success to update ratio via moving average
    class MockUsage:
      def __init__(self, prompt_tokens, completion_tokens):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.total_tokens = prompt_tokens + completion_tokens

    class MockDelta:
      def __init__(self, content=None):
        self.content = content
        self.tool_calls = None

    class MockChoice:
      def __init__(self, delta):
        self.delta = delta

    class MockChunk:
      def __init__(self, choices, usage=None):
        self.choices = choices
        self.usage = usage

    mock_usage = MockUsage(prompt_tokens=100, completion_tokens=10)
    mock_chunks = [
      MockChunk([MockChoice(MockDelta(content="Hello!"))], usage=mock_usage)
    ]

    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = mock_chunks
    session.messages.append({"role": "user", "content": "a" * 120})

    with mock.patch("json.dumps", return_value="a" * 200):
      session.run_llm_cycle()

    # Dynamic ratio should update: 0.8 * 0.25 + 0.2 * (100 / 200) = 0.2 + 0.1 = 0.3
    self.assertAlmostEqual(session.token_to_char_ratio, 0.3)
    self.assertEqual(session.count_tokens_estimate("hello world"), 3)

    # 3. Test saving and loading persistence
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
      tmp_path = tmp.name
    try:
      session.save_session(tmp_path)
      
      new_session = ChatbotSession(
        provider="openrouter",
        model="mock-model",
        context_size=1000,
        sandbox=self.sandbox_dir
      )
      new_session.load_session(tmp_path)
      self.assertAlmostEqual(new_session.token_to_char_ratio, 0.3)
      self.assertEqual(new_session.count_tokens_estimate("hello world"), 3)
    finally:
      if os.path.exists(tmp_path):
        os.remove(tmp_path)

  def test_model_specific_token_usage(self):
    import json
    import tempfile
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="model-A",
      context_size=1000,
      sandbox=self.sandbox_dir
    )

    # 1. Verify initial empty state
    self.assertEqual(session.model_usage, {})

    # Mock classes for helper
    class MockUsage:
      def __init__(self, prompt_tokens, completion_tokens):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.total_tokens = prompt_tokens + completion_tokens

    class MockDelta:
      def __init__(self, content=None):
        self.content = content
        self.tool_calls = None

    class MockChoice:
      def __init__(self, delta):
        self.delta = delta

    class MockChunk:
      def __init__(self, choices, usage=None):
        self.choices = choices
        self.usage = usage

    # 2. Consume tokens on model-A
    mock_usage_a = MockUsage(prompt_tokens=100, completion_tokens=10)
    mock_chunks_a = [
      MockChunk([MockChoice(MockDelta(content="Response A"))], usage=mock_usage_a)
    ]
    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = mock_chunks_a
    session.messages.append({"role": "user", "content": "Query A"})

    session.run_llm_cycle()
    
    self.assertEqual(session.model_usage["model-A"]["prompt_tokens"], 100)
    self.assertEqual(session.model_usage["model-A"]["completion_tokens"], 10)
    self.assertEqual(session.cumulative_prompt_tokens, 100)
    self.assertEqual(session.cumulative_completion_tokens, 10)

    # 3. Switch to model-B and consume tokens
    session.model = "model-B"
    mock_usage_b = MockUsage(prompt_tokens=200, completion_tokens=20)
    mock_chunks_b = [
      MockChunk([MockChoice(MockDelta(content="Response B"))], usage=mock_usage_b)
    ]
    session.client.chat.completions.create.return_value = mock_chunks_b
    session.messages.append({"role": "user", "content": "Query B"})

    session.run_llm_cycle()

    # Verify model-specific partitioning
    self.assertEqual(session.model_usage["model-A"]["prompt_tokens"], 100)
    self.assertEqual(session.model_usage["model-A"]["completion_tokens"], 10)
    self.assertEqual(session.model_usage["model-B"]["prompt_tokens"], 200)
    self.assertEqual(session.model_usage["model-B"]["completion_tokens"], 20)
    
    # Global counts should be cumulative
    self.assertEqual(session.cumulative_prompt_tokens, 300)
    self.assertEqual(session.cumulative_completion_tokens, 30)

    # 4. Save and load session persistence
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
      tmp_path = tmp.name
    try:
      session.save_session(tmp_path)
      
      new_session = ChatbotSession(
        provider="openrouter",
        model="model-B",
        context_size=1000,
        sandbox=self.sandbox_dir
      )
      new_session.load_session(tmp_path)
      
      self.assertEqual(new_session.model_usage["model-A"]["prompt_tokens"], 100)
      self.assertEqual(new_session.model_usage["model-B"]["prompt_tokens"], 200)
      self.assertEqual(new_session.cumulative_prompt_tokens, 300)
      
      # 5. Legacy migration test
      legacy_data = {
        "provider": "openrouter",
        "model": "model-legacy",
        "cumulative_prompt_tokens": 500,
        "cumulative_completion_tokens": 50,
      }
      with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(legacy_data, f)
        
      legacy_session = ChatbotSession(
        provider="openrouter",
        model="model-legacy",
        context_size=1000,
        sandbox=self.sandbox_dir
      )
      legacy_session.load_session(tmp_path)
      
      # Verified it migrated to the active model in the loaded legacy session
      self.assertEqual(legacy_session.model_usage["model-legacy"]["prompt_tokens"], 500)
      self.assertEqual(legacy_session.model_usage["model-legacy"]["completion_tokens"], 50)
    finally:
      if os.path.exists(tmp_path):
        os.remove(tmp_path)

  def test_prune_history_strips_orphaned_assistant_tool_calls(self):
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="gpt-luna-pro",
      context_size=10000,
      sandbox=self.sandbox_dir
    )
    session.messages = [
      {"role": "user", "content": "Hello"},
      {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": "orphan_1", "type": "function", "function": {"name": "t1", "arguments": "{}"}}]
      },
      {
        "role": "assistant",
        "content": "Checking files...",
        "tool_calls": [{"id": "orphan_2", "type": "function", "function": {"name": "t2", "arguments": "{}"}}]
      },
      {
        "role": "assistant",
        "content": None,
        "tool_calls": [
          {"id": "valid_1", "type": "function", "function": {"name": "t3", "arguments": "{}"}},
          {"id": "orphan_3", "type": "function", "function": {"name": "t4", "arguments": "{}"}},
        ]
      },
      {"role": "tool", "tool_call_id": "valid_1", "name": "t3", "content": "ok"},
    ]

    pruned = session.prune_history(log=False)
    # system + user + "Checking files..." + partial assistant + tool
    self.assertEqual(len(pruned), 5)
    self.assertEqual(pruned[1]["content"], "Hello")
    self.assertEqual(pruned[2]["content"], "Checking files...")
    self.assertNotIn("tool_calls", pruned[2])
    self.assertEqual([tc["id"] for tc in pruned[3]["tool_calls"]], ["valid_1"])
    self.assertEqual(pruned[4]["tool_call_id"], "valid_1")

  def test_run_llm_cycle_interrupt_records_synthetic_tool_outputs(self):
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="gpt-luna-pro",
      context_size=10000,
      sandbox=self.sandbox_dir,
      headless=True
    )
    session.add_user_message("Run two tools")

    def make_tc(idx, call_id, name):
      tc = mock.Mock()
      tc.index = idx
      tc.id = call_id
      tc.function = mock.Mock()
      tc.function.name = name
      tc.function.arguments = "{}"
      return tc

    chunk = mock.Mock()
    chunk.usage = None
    chunk.model_extra = None
    delta = mock.Mock()
    delta.content = None
    delta.reasoning = None
    delta.reasoning_content = None
    delta.reasoning_details = None
    delta.thought_signature = None
    delta.model_extra = None
    delta.tool_calls = [make_tc(0, "call_ok", "tool_a"), make_tc(1, "call_int", "tool_b")]
    choice = mock.Mock()
    choice.delta = delta
    choice.finish_reason = "tool_calls"
    choice.model_extra = None
    chunk.choices = [choice]

    session.client = mock.Mock()
    session.client.chat.completions.create.return_value = [chunk]

    with mock.patch("chatty.llm.execute_tool", side_effect=["first_result", KeyboardInterrupt()]):
      with self.assertRaises(KeyboardInterrupt):
        session.run_llm_cycle()

    tool_msgs = [m for m in session.messages if m.get("role") == "tool"]
    self.assertEqual(len(tool_msgs), 2)
    self.assertEqual(tool_msgs[0]["tool_call_id"], "call_ok")
    self.assertEqual(tool_msgs[0]["content"], "first_result")
    self.assertEqual(tool_msgs[1]["tool_call_id"], "call_int")
    self.assertIn("interrupted", tool_msgs[1]["content"].lower())

  def test_run_llm_cycle_finish_reason_length_drops_partial_tool_calls(self):
    import unittest.mock as mock
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="gpt-luna-pro",
      context_size=10000,
      sandbox=self.sandbox_dir,
      headless=True
    )
    session.add_user_message("Do something")

    tc = mock.Mock()
    tc.index = 0
    tc.id = "call_trunc"
    tc.function = mock.Mock()
    tc.function.name = "tool_a"
    tc.function.arguments = '{"x": '

    chunk_len = mock.Mock()
    chunk_len.usage = None
    chunk_len.model_extra = None
    delta_len = mock.Mock()
    delta_len.content = "Partial"
    delta_len.reasoning = None
    delta_len.reasoning_content = None
    delta_len.reasoning_details = None
    delta_len.thought_signature = None
    delta_len.model_extra = None
    delta_len.tool_calls = [tc]
    choice_len = mock.Mock()
    choice_len.delta = delta_len
    choice_len.finish_reason = "length"
    choice_len.model_extra = None
    chunk_len.choices = [choice_len]

    chunk_done = mock.Mock()
    chunk_done.usage = None
    chunk_done.model_extra = None
    delta_done = mock.Mock()
    delta_done.content = "Finished"
    delta_done.reasoning = None
    delta_done.reasoning_content = None
    delta_done.reasoning_details = None
    delta_done.thought_signature = None
    delta_done.model_extra = None
    delta_done.tool_calls = None
    choice_done = mock.Mock()
    choice_done.delta = delta_done
    choice_done.finish_reason = "stop"
    choice_done.model_extra = None
    chunk_done.choices = [choice_done]

    session.client = mock.Mock()
    session.client.chat.completions.create.side_effect = [[chunk_len], [chunk_done]]

    session.run_llm_cycle()

    assistant_msgs = [m for m in session.messages if m.get("role") == "assistant"]
    self.assertEqual(len(assistant_msgs), 2)
    self.assertNotIn("tool_calls", assistant_msgs[0])
    self.assertEqual(assistant_msgs[1]["content"], "Finished")


if __name__ == "__main__":
    unittest.main()
