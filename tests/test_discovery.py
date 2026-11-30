import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import sys

# Ensure src is in python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))

from chatty.session import ChatbotSession
from chatty.discovery import (
  DISCOVERY_TOOL_NAMES,
  REPO_SCOUT_TOOL_NAMES,
  WEB_RESEARCH_TOOL_NAMES,
  extract_session_context,
  build_discovery_system_prompt,
  build_web_research_system_prompt,
  run_discovery,
  run_web_research
)
from chatty.tools.registry import handle_discover_context, handle_web_research, TOOL_REGISTRY
from chatty.commands import cmd_discover, cmd_discovery_model, cmd_web_research
from chatty.ui import ChattyCompleter
from prompt_toolkit.document import Document


class TestDiscoveryAgent(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.sandbox_dir = self.enterContext(tempfile.TemporaryDirectory())
    self.session = ChatbotSession(
      provider="ollama",
      model="test-model",
      sandbox=self.sandbox_dir,
      headless=True,
      discovery_model="test-scout",
      discovery_loops=5
    )

  def tearDown(self):
    os.chdir(self.old_cwd)

  def test_discovery_tool_restrictions(self):
    # Only read-only tools should be allowed
    self.assertIn("read_file", DISCOVERY_TOOL_NAMES)
    self.assertIn("search_grep", DISCOVERY_TOOL_NAMES)
    self.assertIn("locate_files", DISCOVERY_TOOL_NAMES)
    self.assertIn("get_outline", DISCOVERY_TOOL_NAMES)
    self.assertIn("find_symbol", DISCOVERY_TOOL_NAMES)

    # Prohibited write / execution tools
    self.assertNotIn("write_file", DISCOVERY_TOOL_NAMES)
    self.assertNotIn("patch_file", DISCOVERY_TOOL_NAMES)
    self.assertNotIn("run_command", DISCOVERY_TOOL_NAMES)
    self.assertNotIn("delete_file", DISCOVERY_TOOL_NAMES)
    self.assertNotIn("discover_context", DISCOVERY_TOOL_NAMES)

  def test_extract_session_context_empty(self):
    self.session.messages.clear()
    context = extract_session_context(self.session)
    self.assertEqual(context, "")

  def test_extract_session_context_with_history(self):
    self.session.messages.append({
      "role": "user",
      "content": "Please inspect the authentication module."
    })
    self.session.messages.append({
      "role": "assistant",
      "content": "Looking at auth.py",
      "tool_calls": [{
        "id": "call_1",
        "type": "function",
        "function": {
          "name": "read_file",
          "arguments": '{"path": "src/auth.py"}'
        }
      }]
    })

    context = extract_session_context(self.session)
    self.assertIn("## Existing Session Context", context)
    self.assertIn("src/auth.py", context)
    self.assertIn("Please inspect the authentication module.", context)

  def test_build_discovery_system_prompt(self):
    task = "Find where user tokens are verified"
    prompt = build_discovery_system_prompt(self.session, task)
    self.assertIn("Workspace Discovery & Reconnaissance Agent", prompt)
    self.assertIn(task, prompt)
    self.assertIn("DO NOT write code", prompt)
    self.assertIn("### Target Files & Line Ranges", prompt)
    self.assertIn("### Key Symbols & Definitions", prompt)

  def test_discover_context_tool_registry(self):
    self.assertIn("discover_context", TOOL_REGISTRY)

    err = handle_discover_context({}, self.session)
    self.assertIn("Missing parameter 'task'", err)

  @patch("chatty.discovery.run_discovery")
  def test_handle_discover_context(self, mock_run):
    mock_run.return_value = "### Discovered Context\n- file.py: L1-L10"
    res = handle_discover_context({"task": "investigate login"}, self.session)
    self.assertEqual(res, "### Discovered Context\n- file.py: L1-L10")
    mock_run.assert_called_once_with(self.session, "investigate login")

  def test_cmd_discovery_model(self):
    # View model
    res = cmd_discovery_model(self.session, "")
    self.assertTrue(res)

    # Switch model
    res = cmd_discovery_model(self.session, "fast-scout-model")
    self.assertTrue(res)
    self.assertEqual(self.session.get_discovery_model(), "fast-scout-model")

  @patch("chatty.discovery.run_discovery")
  def test_cmd_discover(self, mock_run):
    # Empty query
    res = cmd_discover(self.session, "")
    self.assertTrue(res)

    # Valid query
    mock_run.return_value = "### Target Files\n- `main.py`: L1-L20"
    init_msg_count = len(self.session.messages)
    res = cmd_discover(self.session, "check startup sequence")
    self.assertTrue(res)
    mock_run.assert_called_once_with(self.session, "check startup sequence")

    # Context was injected into messages
    self.assertEqual(len(self.session.messages), init_msg_count + 2)
    self.assertEqual(self.session.messages[-2]["role"], "user")
    self.assertIn("check startup sequence", self.session.messages[-2]["content"])
    self.assertIn("main.py", self.session.messages[-2]["content"])

  def test_chatty_completer_discovery_model(self):
    self.session.available_models = [
      {"id": "qwen2.5-coder:7b"},
      {"id": "qwen2.5-coder:32b"},
      {"id": "gpt-4o"}
    ]
    completer = ChattyCompleter(["/discovery_model", "/discover_model", "/oracle", "/model"], session=self.session)

    # Test /discovery_model completion
    doc = Document("/discovery_model qwen")
    completions = list(completer.get_completions(doc, None))
    comp_texts = [c.text for c in completions]
    self.assertIn("qwen2.5-coder:7b", comp_texts)
    self.assertIn("qwen2.5-coder:32b", comp_texts)
    self.assertNotIn("gpt-4o", comp_texts)

    # Test /discover_model completion
    doc2 = Document("/discover_model gp")
    completions2 = list(completer.get_completions(doc2, None))
    comp_texts2 = [c.text for c in completions2]
    self.assertIn("gpt-4o", comp_texts2)

  def test_session_state_persistence(self):
    self.session.discovery_model = "scout-persisted"
    self.session.discovery_loops = 25
    save_path = os.path.join(self.sandbox_dir, "session_dump.json")
    self.session.save_session(save_path)

    new_session = ChatbotSession(
      provider="ollama",
      model="test-model",
      sandbox=self.sandbox_dir,
      headless=True
    )
    new_session.load_session(save_path)
    self.assertEqual(new_session.get_discovery_model(), "scout-persisted")
    self.assertEqual(new_session.discovery_loops, 25)

  def test_openrouter_provider_dynamic_discovery_model(self):
    from chatty.providers import OpenRouterProvider
    prov = OpenRouterProvider()

    mock_models = [
      {
        "id": "expensive/model",
        "pricing_input": 5.0,
        "pricing_output": 15.0,
        "supported_parameters": ["tools"]
      },
      {
        "id": "cheap/general-chat",
        "name": "General Chat",
        "description": "A general chat bot",
        "pricing_input": 0.05,
        "pricing_output": 0.10,
        "supported_parameters": ["tools"]
      },
      {
        "id": "cheap/fast-coder",
        "name": "Fast Coder",
        "description": "A fast programming model",
        "pricing_input": 0.08,
        "pricing_output": 0.15,
        "supported_parameters": ["tools"]
      }
    ]

    with patch.object(prov, "fetch_models", return_value=mock_models):
      chosen = prov.get_default_discovery_model()
      # Should prefer the coding model within price bounds
      self.assertEqual(chosen, "cheap/fast-coder")

  def test_ollama_provider_discovery_model(self):
    from chatty.providers import OllamaProvider
    prov = OllamaProvider()

    mock_models = [
      {"id": "llama3:8b", "name": "llama3"},
      {"id": "qwen2.5-coder:7b", "name": "qwen2.5-coder"}
    ]
    with patch.object(prov, "fetch_models", return_value=mock_models):
      chosen = prov.get_default_discovery_model()
      self.assertEqual(chosen, "qwen2.5-coder:7b")

  @patch("chatty.llm.execute_tool")
  @patch("chatty.llm.optional_live")
  def test_discover_context_bypasses_outer_live(self, mock_optional_live, mock_execute_tool):
    from types import SimpleNamespace
    mock_execute_tool.return_value = "### Discovered Dossier"
    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    mock_client = MagicMock()
    self.session.client = mock_client
    self.session.headless = False

    # Mock tool call chunk followed by completion chunk
    mock_tool_call = SimpleNamespace(
      id="call_disc_123",
      index=0,
      function=SimpleNamespace(
        name="discover_context",
        arguments='{"task": "investigate auth flow"}'
      )
    )

    chunk_turn1 = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=[mock_tool_call]))],
      usage=None,
      model_extra=None
    )
    chunk_turn2 = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Done investigating", tool_calls=None))],
      usage=None,
      model_extra=None
    )

    mock_client.chat.completions.create.side_effect = [[chunk_turn1], [chunk_turn2]]

    self.session.messages = [{"role": "user", "content": "Help with auth"}]
    with patch("time.sleep"):
      self.session.run_llm_cycle()

    mock_execute_tool.assert_called_once_with("discover_context", {"task": "investigate auth flow"}, self.session)

    # Verify optional_live was never called with "🔧 Executing Tool" panel
    for call in mock_optional_live.call_args_list:
      renderable = call.args[0] if call.args else call.kwargs.get("renderable")
      if hasattr(renderable, "panels"):
        for p in renderable.panels:
          self.assertNotEqual(p.get("title"), "🔧 Executing Tool")

  def test_web_research_tool_restrictions(self):
    self.assertIn("search_web", WEB_RESEARCH_TOOL_NAMES)
    self.assertIn("fetch_url", WEB_RESEARCH_TOOL_NAMES)

    self.assertNotIn("read_file", WEB_RESEARCH_TOOL_NAMES)
    self.assertNotIn("write_file", WEB_RESEARCH_TOOL_NAMES)
    self.assertNotIn("run_command", WEB_RESEARCH_TOOL_NAMES)
    self.assertNotIn("patch_file", WEB_RESEARCH_TOOL_NAMES)

  def test_build_web_research_system_prompt(self):
    query = "How to configure httpx timeout in Python"
    prompt = build_web_research_system_prompt(query)
    self.assertIn("Technical Web Research & Documentation Scout", prompt)
    self.assertIn(query, prompt)
    self.assertIn("search_web", prompt)
    self.assertIn("fetch_url", prompt)
    self.assertIn("PRESERVE TECHNICAL FIDELITY", prompt)
    self.assertIn("### Code Examples & API Signatures", prompt)
    self.assertIn("### References & Sources", prompt)

  def test_web_research_tool_registry(self):
    self.assertIn("web_research", TOOL_REGISTRY)

    err = handle_web_research({}, self.session)
    self.assertIn("Missing parameter 'query'", err)

  @patch("chatty.discovery.run_web_research")
  def test_handle_web_research(self, mock_run):
    mock_run.return_value = "### Technical Briefing\n- use httpx.Timeout(10.0)"
    res = handle_web_research({"query": "httpx timeout configuration"}, self.session)
    self.assertEqual(res, "### Technical Briefing\n- use httpx.Timeout(10.0)")
    mock_run.assert_called_once_with(self.session, "httpx timeout configuration")

  @patch("chatty.discovery.run_web_research")
  def test_cmd_web_research(self, mock_run):
    # Empty query
    res = cmd_web_research(self.session, "")
    self.assertTrue(res)

    # Valid query
    mock_run.return_value = "### Technical Briefing\n- documentation snippet"
    init_msg_count = len(self.session.messages)
    res = cmd_web_research(self.session, "pydantic v2 migration")
    self.assertTrue(res)
    mock_run.assert_called_once_with(self.session, "pydantic v2 migration")

    # Injected into session messages
    self.assertEqual(len(self.session.messages), init_msg_count + 2)
    self.assertEqual(self.session.messages[-2]["role"], "user")
    self.assertIn("pydantic v2 migration", self.session.messages[-2]["content"])
    self.assertIn("documentation snippet", self.session.messages[-2]["content"])

  def test_main_llm_tools_filter_search_web(self):
    tools = self.session.get_tools()
    tool_names = [t["function"]["name"] for t in tools]
    self.assertIn("web_research", tool_names)
    self.assertIn("discover_context", tool_names)
    self.assertIn("fetch_url", tool_names)
    self.assertNotIn("search_web", tool_names)

  @patch("chatty.discovery.optional_live")
  def test_run_discovery_shows_query_in_panel(self, mock_optional_live):
    from types import SimpleNamespace
    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    mock_chunk = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Done dossier", tool_calls=None))],
      usage=None,
      model_extra=None
    )
    with patch.object(self.session, "_create_completion", return_value=[mock_chunk]):
      task_str = "Inspect [user] tokens in auth.py"
      res = run_discovery(self.session, task_str, max_loops=1)
      self.assertEqual(res, "Done dossier")

    self.assertTrue(mock_optional_live.called)
    captured_contents = []
    for call in mock_optional_live.call_args_list:
      layout = call.args[0] if call.args else call.kwargs.get("renderable")
      if hasattr(layout, "panels"):
        for p in layout.panels:
          content = p.get("content")
          text_str = content.plain if hasattr(content, "plain") else str(content)
          captured_contents.append(text_str)

    self.assertTrue(any("Query: Inspect [user] tokens in auth.py" in c for c in captured_contents))
    self.assertTrue(any("Investigation step 1/1" in c for c in captured_contents))

  @patch("chatty.discovery.optional_live")
  def test_run_web_research_shows_query_in_panel(self, mock_optional_live):
    from types import SimpleNamespace
    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    mock_chunk = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Done briefing", tool_calls=None))],
      usage=None,
      model_extra=None
    )
    with patch.object(self.session, "_create_completion", return_value=[mock_chunk]):
      query_str = "httpx timeout options\nand retry policy"
      res = run_web_research(self.session, query_str, max_loops=1)
      self.assertEqual(res, "Done briefing")

    self.assertTrue(mock_optional_live.called)
    captured_contents = []
    for call in mock_optional_live.call_args_list:
      layout = call.args[0] if call.args else call.kwargs.get("renderable")
      if hasattr(layout, "panels"):
        for p in layout.panels:
          content = p.get("content")
          text_str = content.plain if hasattr(content, "plain") else str(content)
          captured_contents.append(text_str)

    self.assertTrue(any("Query:\nhttpx timeout options\nand retry policy" in c for c in captured_contents))
    self.assertTrue(any("Investigation step 1/1" in c for c in captured_contents))

  @patch("chatty.discovery.optional_live")
  def test_run_discovery_retries_on_stream_timeout(self, mock_optional_live):
    from types import SimpleNamespace
    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    # First attempt raises TimeoutError during stream iteration, second attempt succeeds
    def mock_failing_stream():
      raise TimeoutError("Stream stalled: no chunk received for 60.0s")
      yield None

    mock_chunk = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Recovered dossier", tool_calls=None))],
      usage=None,
      model_extra=None
    )

    with patch("time.sleep"):
      with patch.object(self.session, "_create_completion", side_effect=[mock_failing_stream(), [mock_chunk]]):
        res = run_discovery(self.session, "Test task", max_loops=1)
        self.assertEqual(res, "Recovered dossier")

  @patch("chatty.discovery.optional_live")
  def test_turn_limit_triggers_streamed_synthesis(self, mock_optional_live):
    from types import SimpleNamespace
    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    # Loop turn 1: agent calls a tool (grep_files)
    tc = SimpleNamespace(
      id="tc1",
      index=0,
      function=SimpleNamespace(name="grep_files", arguments='{"pattern": "def login"}')
    )
    turn1_chunk = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Investigating auth", tool_calls=[tc]))],
      usage=None,
      model_extra=None
    )

    # Synthesis turn: agent synthesizes final briefing
    synthesis_chunk = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Synthesized Dossier", tool_calls=None))],
      usage=None,
      model_extra=None
    )

    with patch("time.sleep"):
      with patch("chatty.discovery.execute_tool", return_value="src/auth.py:10: def login"):
        with patch.object(self.session, "_create_completion", side_effect=[[turn1_chunk], [synthesis_chunk]]) as mock_create:
          res = run_discovery(self.session, "Find login function", max_loops=1)
          self.assertEqual(res, "Synthesized Dossier")
          self.assertEqual(mock_create.call_count, 2)
          # Second call should have stream=True
          synthesis_kwargs = mock_create.call_args_list[1].kwargs
          self.assertTrue(synthesis_kwargs.get("stream"))

    # Verify panel was updated to show synthesis message
    captured_contents = []
    for call in mock_optional_live.call_args_list:
      layout = call.args[0] if call.args else call.kwargs.get("renderable")
      if hasattr(layout, "panels"):
        for p in layout.panels:
          content = p.get("content")
          text_str = content.plain if hasattr(content, "plain") else str(content)
          captured_contents.append(text_str)

    self.assertTrue(any("Investigation limit reached" in c for c in captured_contents))
    self.assertTrue(any("Synthesizing final briefing" in c for c in captured_contents))

  @patch("chatty.discovery.optional_live")
  def test_turn_limit_synthesis_failure_falls_back_to_gathered_findings(self, mock_optional_live):
    from types import SimpleNamespace
    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    # Loop turn 1: agent calls a tool
    tc = SimpleNamespace(
      id="tc1",
      index=0,
      function=SimpleNamespace(name="read_file", arguments='{"file_path": "main.py"}')
    )
    turn1_chunk = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Reading main", tool_calls=[tc]))],
      usage=None,
      model_extra=None
    )

    # Synthesis fails repeatedly
    with patch("time.sleep"):
      with patch("chatty.discovery.execute_tool", return_value="import os\nimport sys\napp = create_app()"):
        with patch.object(self.session, "_create_completion", side_effect=[[turn1_chunk], Exception("API timeout"), Exception("API timeout"), Exception("API timeout")]):
          res = run_discovery(self.session, "Find entrypoint", max_loops=1)
          self.assertIn("Investigation Findings (Turn Limit Reached)", res)
          self.assertIn("read_file", res)
          self.assertIn("create_app()", res)

  @patch("chatty.discovery.optional_live")
  def test_run_discovery_passes_discovery_timeout(self, mock_optional_live):
    from types import SimpleNamespace
    self.session.config.discovery_timeout = 42.0
    mock_chunk = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Done dossier", tool_calls=None))],
      usage=None,
      model_extra=None
    )
    with patch.object(self.session, "_create_completion", return_value=[mock_chunk]) as mock_create:
      res = run_discovery(self.session, "Test timeout", max_loops=1)
      self.assertEqual(res, "Done dossier")
      self.assertEqual(mock_create.call_args.kwargs.get("timeout"), 42.0)

  @patch("chatty.discovery.optional_live")
  def test_run_discovery_displays_thinking_tokens(self, mock_optional_live):
    from types import SimpleNamespace
    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    chunk1 = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content=None, reasoning="Analyzing auth module...", tool_calls=None))],
      usage=None,
      model_extra=None
    )
    chunk2 = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Dossier ready", tool_calls=None))],
      usage=None,
      model_extra=None
    )

    curr_time = [100.0]
    def mock_time():
      curr_time[0] += 5.1
      return curr_time[0]

    with patch("chatty.discovery.time.time", side_effect=mock_time):
      with patch.object(self.session, "_create_completion", return_value=[chunk1, chunk2]):
        res = run_discovery(self.session, "Inspect auth", max_loops=1)
        self.assertEqual(res, "Dossier ready")

    captured_contents = []
    for call in mock_optional_live.call_args_list:
      layout = call.args[0] if call.args else call.kwargs.get("renderable")
      if hasattr(layout, "panels"):
        for p in layout.panels:
          content = p.get("content")
          text_str = content.plain if hasattr(content, "plain") else str(content)
          captured_contents.append(text_str)

    self.assertTrue(any("Thinking:" in c and "tokens" in c for c in captured_contents))

  @patch("chatty.discovery.optional_live")
  def test_run_discovery_thinking_budget_exceeded_user_stop(self, mock_optional_live):
    from types import SimpleNamespace
    self.session.headless = False
    self.session.config.max_thinking_chars = 50

    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    excessive_thinking = "This is a very long chain of reasoning that exceeds the configured test limit."
    chunk_excessive = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content=None, reasoning=excessive_thinking, tool_calls=None))],
      usage=None,
      model_extra=None
    )
    chunk_recovered = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Self-corrected dossier", tool_calls=None))],
      usage=None,
      model_extra=None
    )

    with patch("time.sleep"):
      with patch("chatty.discovery.sys.stdin.isatty", return_value=True):
        with patch("chatty.discovery.select.select", return_value=([sys.stdin], [], [])):
          with patch("chatty.discovery.sys.stdin.readline", return_value="s\n"):
            with patch.object(self.session, "_create_completion", side_effect=[[chunk_excessive], [chunk_recovered]]) as mock_create:
              res = run_discovery(self.session, "Inspect security", max_loops=1)
              self.assertEqual(res, "Self-corrected dossier")
              self.assertEqual(mock_create.call_count, 2)
              second_call_messages = mock_create.call_args_list[1].kwargs["messages"]
              self.assertTrue(any("exceeded the thinking budget" in m.get("content", "") for m in second_call_messages))

  @patch("chatty.discovery.optional_live")
  def test_run_discovery_thinking_budget_user_let_go(self, mock_optional_live):
    from types import SimpleNamespace
    self.session.headless = False
    self.session.config.max_thinking_chars = 50

    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    excessive_thinking = "This is a very long chain of reasoning that exceeds the configured test limit."
    chunk1 = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content=None, reasoning=excessive_thinking, tool_calls=None))],
      usage=None,
      model_extra=None
    )
    chunk2 = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Final result after let go", tool_calls=None))],
      usage=None,
      model_extra=None
    )

    with patch("time.sleep"):
      with patch("chatty.discovery.sys.stdin.isatty", return_value=True):
        with patch("chatty.discovery.select.select", return_value=([sys.stdin], [], [])):
          with patch("chatty.discovery.sys.stdin.readline", return_value="l\n"):
            with patch.object(self.session, "_create_completion", return_value=[chunk1, chunk2]) as mock_create:
              res = run_discovery(self.session, "Inspect security", max_loops=1)
              self.assertEqual(res, "Final result after let go")
              self.assertEqual(mock_create.call_count, 1)

  @patch("chatty.discovery.optional_live")
  def test_run_discovery_repetition_loop_aborts_and_retries(self, mock_optional_live):
    from types import SimpleNamespace
    mock_live = MagicMock()
    mock_optional_live.return_value.__enter__.return_value = mock_live

    repeated_thinking = "Let me think about this step. " * 30
    chunk_repeating = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content=None, reasoning=repeated_thinking, tool_calls=None))],
      usage=None,
      model_extra=None
    )
    chunk_ok = SimpleNamespace(
      choices=[SimpleNamespace(delta=SimpleNamespace(content="Recovered after repetition", tool_calls=None))],
      usage=None,
      model_extra=None
    )

    with patch("time.sleep"):
      with patch.object(self.session, "_create_completion", side_effect=[[chunk_repeating], [chunk_ok]]) as mock_create:
        res = run_discovery(self.session, "Inspect repetition", max_loops=1)
        self.assertEqual(res, "Recovered after repetition")
        self.assertEqual(mock_create.call_count, 2)


class TestTimeoutStreamWrapper(unittest.TestCase):

  def test_wrapper_yields_all_items(self):
    from chatty.utils import TimeoutStreamWrapper
    items = [1, 2, 3, 4]
    wrapper = TimeoutStreamWrapper(iter(items), timeout=5.0)
    result = list(wrapper)
    self.assertEqual(result, [1, 2, 3, 4])

  def test_wrapper_raises_timeout_on_stall(self):
    import time
    from chatty.utils import TimeoutStreamWrapper

    def stalling_generator():
      yield "first"
      time.sleep(1.0)
      yield "second"

    wrapper = TimeoutStreamWrapper(stalling_generator(), timeout=0.1)
    self.assertEqual(next(wrapper), "first")
    with self.assertRaises(TimeoutError):
      next(wrapper)

  def test_wrapper_close_calls_stream_close(self):
    from chatty.utils import TimeoutStreamWrapper
    mock_stream = MagicMock()
    mock_stream.__iter__.return_value = iter([1, 2, 3])
    wrapper = TimeoutStreamWrapper(mock_stream, timeout=5.0)
    wrapper.close()
    mock_stream.close.assert_called_once()

  def test_wrapper_close_cleans_up_nested_litellm_streams(self):
    from chatty.utils import TimeoutStreamWrapper
    mock_stream = MagicMock()
    mock_cs = MagicMock()
    mock_resp_iter = MagicMock()
    mock_underlying = MagicMock()
    mock_http_resp = MagicMock()

    mock_resp_iter._response = mock_underlying
    mock_cs.streaming_response = mock_resp_iter
    mock_cs.response_iterator = None
    mock_cs.http_response = mock_http_resp
    mock_stream.completion_stream = mock_cs

    mock_stream.__iter__.return_value = iter([1, 2, 3])
    wrapper = TimeoutStreamWrapper(mock_stream, timeout=5.0)
    wrapper.close()

    mock_stream.close.assert_called_once()
    mock_cs.close.assert_called_once()
    mock_resp_iter.close.assert_called_once()
    mock_underlying.close.assert_called_once()
    mock_http_resp.close.assert_called_once()

  def test_create_completion_restores_missing_custom_provider_map(self):
    import litellm
    from chatty.session import ChatbotSession

    session = ChatbotSession(provider="openrouter", model="test-model", headless=True)
    session.client = object()

    orig_map = getattr(litellm, "custom_provider_map", None)
    if hasattr(litellm, "custom_provider_map"):
      delattr(litellm, "custom_provider_map")

    try:
      with patch.dict("sys.modules", {"litellm": litellm}):
        with patch.object(litellm, "completion", return_value="mock_response"):
          # When reload is invoked, ensure mock is applied or completion handled
          res = session._create_completion(model="test-model")
          self.assertTrue(hasattr(litellm, "custom_provider_map"))
          self.assertIsInstance(litellm.custom_provider_map, list)
    except Exception:
      # If completion attempted real call due to reload restoring original function,
      # custom_provider_map must still have been restored!
      self.assertTrue(hasattr(litellm, "custom_provider_map"))
      self.assertIsInstance(litellm.custom_provider_map, list)
    finally:
      if orig_map is not None:
        litellm.custom_provider_map = orig_map


if __name__ == "__main__":
  unittest.main()
