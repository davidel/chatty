import os
import shutil
import tempfile
import unittest
import sys

# Ensure src is in python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))

from chatty.tools import execute_tool, TOOLS_SCHEMA
from chatty.tools.file_ops import tool_write_file, tool_read_file
from chatty.tools.search_ops import tool_locate_files
from chatty.tools.system_ops import tool_sleep
from chatty.tools.web_ops import tool_search_web


class TestToolsModularity(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.sandbox_dir = self.enterContext(tempfile.TemporaryDirectory())

  def tearDown(self):
    os.chdir(self.old_cwd)

  def test_schema_validity(self):
    self.assertTrue(len(TOOLS_SCHEMA) > 0)
    names = [t["function"]["name"] for t in TOOLS_SCHEMA]
    self.assertIn("read_file", names)
    self.assertIn("write_file", names)
    self.assertIn("search_grep", names)
    self.assertIn("hex_dump", names)

  def test_file_ops_modular(self):
    write_res = tool_write_file(self.sandbox_dir, "test.txt", "Hello Modular Tools")
    self.assertEqual(write_res, "Successfully wrote to file 'test.txt'.")
    self.assertTrue(os.path.exists(os.path.join(self.sandbox_dir, "test.txt")))

    read_res = tool_read_file(self.sandbox_dir, "test.txt")
    self.assertEqual(read_res, "Hello Modular Tools")

  def test_write_file_append(self):
    # 1. Append to a new file creates it
    res1 = tool_write_file(self.sandbox_dir, "appended.txt", "first line\n", append=True)
    self.assertEqual(res1, "Successfully appended to file 'appended.txt'.")
    self.assertEqual(tool_read_file(self.sandbox_dir, "appended.txt"), "first line\n")

    # 2. Append to an existing file
    res2 = tool_write_file(self.sandbox_dir, "appended.txt", "second line\n", append=True)
    self.assertEqual(res2, "Successfully appended to file 'appended.txt'.")
    self.assertEqual(tool_read_file(self.sandbox_dir, "appended.txt"), "first line\nsecond line\n")

    # 3. Default append=False overwrites
    res3 = tool_write_file(self.sandbox_dir, "appended.txt", "overwritten\n")
    self.assertEqual(res3, "Successfully wrote to file 'appended.txt'.")
    self.assertEqual(tool_read_file(self.sandbox_dir, "appended.txt"), "overwritten\n")

    # 4. Via execute_tool handler
    import types
    session = types.SimpleNamespace(sandbox=self.sandbox_dir)
    res4 = execute_tool("write_file", {"path": "appended.txt", "content": "third line\n", "append": True}, session)
    self.assertEqual(res4, "Successfully appended to file 'appended.txt'.")
    self.assertEqual(tool_read_file(self.sandbox_dir, "appended.txt"), "overwritten\nthird line\n")

  def test_read_file_clamping_and_bounds(self):
    tool_write_file(self.sandbox_dir, "multi.txt", "line1\nline2\nline3\n")

    # 1. Clamp when end_line exceeds total lines
    res = tool_read_file(self.sandbox_dir, "multi.txt", start_line=2, end_line=10)
    self.assertIn("line2\nline3\n", res)
    self.assertIn("WARNING: Requested end_line (10) exceeds total file lines (3)", res)

    # 2. Clamp with line_numbers=True
    res_ln = tool_read_file(self.sandbox_dir, "multi.txt", start_line=2, end_line=10, line_numbers=True)
    self.assertIn("2: line2\n3: line3\n", res_ln)
    self.assertIn("WARNING: Requested end_line (10) exceeds total file lines (3)", res_ln)

    # 3. start_line out of range is a hard error
    res_err = tool_read_file(self.sandbox_dir, "multi.txt", start_line=5, end_line=10)
    self.assertEqual(res_err, "Error: start_line 5 is out of range. The file 'multi.txt' has 3 lines.")

    # 4. end_line < start_line is a hard error
    res_inv = tool_read_file(self.sandbox_dir, "multi.txt", start_line=2, end_line=1)
    self.assertEqual(res_inv, "Error: end_line 1 cannot be less than start_line 2.")

    # 5. Empty file returns empty string
    tool_write_file(self.sandbox_dir, "empty.txt", "")
    res_empty = tool_read_file(self.sandbox_dir, "empty.txt", start_line=1, end_line=5)
    self.assertEqual(res_empty, "")

  def test_search_ops_modular(self):
    tool_write_file(self.sandbox_dir, "test_search.py", "print('hello')")
    locate_res = tool_locate_files(self.sandbox_dir, "*.py")
    self.assertIn("test_search.py", locate_res)

  def test_system_ops_modular(self):
    sleep_res = tool_sleep(0.01)
    self.assertIn("Successfully slept for 0.01 seconds", sleep_res)

  def test_patch_file_with_search_replace(self):
    class MockSession:
      def __init__(self, sandbox):
        self.sandbox = sandbox
    session = MockSession(self.sandbox_dir)
    
    test_file = "test_sr.txt"
    with open(os.path.join(self.sandbox_dir, test_file), "w") as f:
      f.write("Line 1\nLine 2\nLine 3\n")
      
    res = execute_tool(
      "patch_file",
      {
        "path": test_file,
        "search": "Line 2",
        "replace": "Line 2 modified"
      },
      session
    )
    self.assertIn("Successfully updated file", res)
    with open(os.path.join(self.sandbox_dir, test_file), "r") as f:
      content = f.read()
    self.assertEqual(content, "Line 1\nLine 2 modified\nLine 3\n")

  def test_patch_file_backslash_tolerance(self):
    class MockSession:
      def __init__(self, sandbox):
        self.sandbox = sandbox
    session = MockSession(self.sandbox_dir)
    
    test_file = "test_backslash.txt"
    with open(os.path.join(self.sandbox_dir, test_file), "w") as f:
      f.write("scdiag-pretrain --datasets HAM10000 \"redlessone/Derm1M\" \\\\\n")
      
    patch_data = """<<<<<<< SEARCH
scdiag-pretrain --datasets HAM10000 "redlessone/Derm1M" \\
=======
scdiag-pretrain --model convvit \\
                --datasets HAM10000 "redlessone/Derm1M" \\
>>>>>>> REPLACE"""
    
    res = execute_tool(
      "patch_file",
      {
        "path": test_file,
        "patch": patch_data
      },
      session
    )
    self.assertIn("Successfully updated file", res)
    with open(os.path.join(self.sandbox_dir, test_file), "r") as f:
      content = f.read()
    self.assertIn("scdiag-pretrain --model convvit \\", content)

  def test_patch_file_verbatim_regex_backslashes(self):
    class MockSession:
      def __init__(self, sandbox):
        self.sandbox = sandbox
    session = MockSession(self.sandbox_dir)

    test_file = "utils_test.py"
    original_code = (
      "def resplit(csstr, sep, unescape=False):\n"
      "  return sp.split(csstr, r'\\s*' + sep + r'\\s*', unescape=unescape)\n"
    )
    with open(os.path.join(self.sandbox_dir, test_file), "w", encoding="utf-8") as f:
      f.write(original_code)

    patch_data = (
      "<<<<<<< SEARCH\n"
      "def resplit(csstr, sep, unescape=False):\n"
      "  return sp.split(csstr, r'\\s*' + sep + r'\\s*', unescape=unescape)\n"
      "=======\n"
      "def resplit(csstr, sep, unescape=False):\n"
      "  \"\"\"Split a string with optional unescaping.\"\"\"\n"
      "  return sp.split(csstr, r'\\s*' + sep + r'\\s*', unescape=unescape)\n"
      ">>>>>>> REPLACE"
    )

    res = execute_tool(
      "patch_file",
      {
        "path": test_file,
        "patch": patch_data,
      },
      session
    )
    self.assertIn("Successfully updated file", res)
    with open(os.path.join(self.sandbox_dir, test_file), "r", encoding="utf-8") as f:
      content = f.read()

    # Must preserve exact single backslash and NOT introduce double backslashes
    self.assertIn("r'\\s*' + sep + r'\\s*'", content)
    self.assertNotIn("r'\\\\s*'", content)

  def test_patch_file_exact_match_preserves_backslash_distinction(self):
    class MockSession:
      def __init__(self, sandbox):
        self.sandbox = sandbox
    session = MockSession(self.sandbox_dir)

    test_file = "distinction_test.py"
    code = (
      "single_slash = r'\\s*'\n"
      "double_slash = r'\\\\s*'\n"
    )
    with open(os.path.join(self.sandbox_dir, test_file), "w", encoding="utf-8") as f:
      f.write(code)

    # Patch only the single_slash line
    res = execute_tool(
      "patch_file",
      {
        "path": test_file,
        "search": "single_slash = r'\\s*'",
        "replace": "single_slash = r'\\s+'",
      },
      session
    )
    self.assertIn("Successfully updated file", res)
    with open(os.path.join(self.sandbox_dir, test_file), "r", encoding="utf-8") as f:
      content = f.read()

    self.assertIn("single_slash = r'\\s+'", content)
    self.assertIn("double_slash = r'\\\\s*'", content)

  def test_patch_file_divergence_diagnostic_no_double_escape_repr(self):
    class MockSession:
      def __init__(self, sandbox):
        self.sandbox = sandbox
    session = MockSession(self.sandbox_dir)

    test_file = "diverge_test.py"
    code = (
      "def match_line(line):\n"
      "  pattern = r'\\s*#\\s*'\n"
      "  return re.match(pattern, line)\n"
    )
    with open(os.path.join(self.sandbox_dir, test_file), "w", encoding="utf-8") as f:
      f.write(code)

    # SEARCH block matches line 1, but line 2 has intentional divergence
    patch_data = (
      "<<<<<<< SEARCH\n"
      "def match_line(line):\n"
      "  pattern = r'different'\n"
      "=======\n"
      "def match_line(line):\n"
      "  pattern = r'new'\n"
      ">>>>>>> REPLACE"
    )

    res = execute_tool(
      "patch_file",
      {
        "path": test_file,
        "patch": patch_data,
      },
      session
    )
    self.assertIn("SEARCH block not found in file", res)
    self.assertIn("Diagnostic: Line 1 matched start of SEARCH", res)
    self.assertIn("diverged at line 2", res)
    # The actual line in file has r'\s*#\s*'. The diagnostic must present it verbatim,
    # NOT Python repr-escaped with double slashes r'\\s*#\\s*'.
    self.assertIn("Actual:   '  pattern = r'\\s*#\\s*''", res)
    self.assertNotIn(r"\\s*", res)

  def test_tool_result_does_not_double_escape_backslashes_in_session(self):
    from unittest.mock import Mock
    import json
    from chatty.session import ChatbotSession

    session = ChatbotSession(
      provider="openrouter",
      model="mock",
      context_size=8192,
      sandbox=self.sandbox_dir,
      max_loops=2
    )

    test_file = "regex_sample.py"
    file_content = "pattern = r'\\s*,\\s*'\nnewline = 'line\\n'\n"
    with open(os.path.join(self.sandbox_dir, test_file), "w", encoding="utf-8") as f:
      f.write(file_content)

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

    mock_tc = MockToolCall(
      id="call_read_regex",
      function=MockFunction(name="read_file", arguments=json.dumps({"path": test_file}))
    )

    mock_chunks = [MockChunk([MockChoice(MockDelta(tool_calls=[mock_tc]))])]
    mock_chunks_second = [MockChunk([MockChoice(MockDelta(content="Done."))])]

    session.client = Mock()
    session.client.chat.completions.create.side_effect = [mock_chunks, mock_chunks_second]

    session.run_llm_cycle()

    tool_msgs = [m for m in session.messages if m.get("role") == "tool"]
    self.assertEqual(len(tool_msgs), 1)
    tool_msg = tool_msgs[0]

    # Verify tool content is raw string containing single backslash, not JSON-wrapped {"output": ...}
    self.assertIsInstance(tool_msg["content"], str)
    self.assertNotIn('{"output":', tool_msg["content"])
    self.assertIn("pattern = r'\\s*,\\s*'", tool_msg["content"])

    # When serialized for HTTP transmission, it must be escaped exactly once
    payload = json.dumps({"messages": [tool_msg]})
    # Single backslash in python string becomes 2 in json wire payload, NOT 4
    self.assertIn(r"r'\\s*,\\s*'", payload)
    self.assertNotIn(r"r'\\\\s*", payload)

  def test_patch_file_dry_run_via_registry(self):
    class MockSession:
      def __init__(self, sandbox):
        self.sandbox = sandbox
    session = MockSession(self.sandbox_dir)

    test_file = "test_reg_dry.txt"
    with open(os.path.join(self.sandbox_dir, test_file), "w") as f:
      f.write("Line A\nLine B\n")

    res = execute_tool(
      "patch_file",
      {
        "path": test_file,
        "search": "Line B",
        "replace": "Line B Replaced",
        "dry_run": True
      },
      session
    )
    self.assertIn("[DRY RUN]", res)
    self.assertIn("would apply successfully", res)
    with open(os.path.join(self.sandbox_dir, test_file), "r") as f:
      self.assertEqual(f.read(), "Line A\nLine B\n")

  def test_patch_file_mixed_patch_and_replace_recovery(self):
    class MockSession:
      def __init__(self, sandbox):
        self.sandbox = sandbox
    session = MockSession(self.sandbox_dir)

    test_file = "test_mixed_args.txt"
    with open(os.path.join(self.sandbox_dir, test_file), "w") as f:
      f.write("alpha\nbeta\ngamma\n")

    res = execute_tool(
      "patch_file",
      {
        "path": test_file,
        "patch": "<<<<<<< SEARCH\nbeta",
        "replace": "BETA",
      },
      session,
    )
    self.assertIn("Successfully updated file", res)
    with open(os.path.join(self.sandbox_dir, test_file), "r") as f:
      self.assertEqual(f.read(), "alpha\nBETA\ngamma\n")

  def test_patch_file_mixed_patch_and_search_rejected(self):
    class MockSession:
      def __init__(self, sandbox):
        self.sandbox = sandbox
    session = MockSession(self.sandbox_dir)

    test_file = "test_mixed_reject.txt"
    with open(os.path.join(self.sandbox_dir, test_file), "w") as f:
      f.write("alpha\n")

    res = execute_tool(
      "patch_file",
      {
        "path": test_file,
        "patch": "<<<<<<< SEARCH\nalpha\n=======\nbeta\n>>>>>>> REPLACE",
        "search": "alpha",
        "replace": "beta",
      },
      session,
    )
    self.assertIn("Do not mix 'patch' with 'search'/'replace'", res)

  def test_brightdata_web_search(self):
    from unittest.mock import patch, MagicMock

    fake_response = MagicMock()
    fake_response.json.return_value = {
      "organic": [
        {
          "title": "Bright Data Result",
          "link": "https://brightdata.com/example",
          "description": "Example description from Bright Data"
        }
      ]
    }
    fake_response.raise_for_status = MagicMock()

    env = {
      "BRIGHTDATA_API_KEY": "test-key-123",
      "BRIGHTDATA_ZONE": "custom_serp"
    }
    with patch.dict(os.environ, env, clear=True):
      with patch("requests.post", return_value=fake_response) as mock_post:
        res = tool_search_web("python programming", max_results=5)
        mock_post.assert_called_once()
        call_args, call_kwargs = mock_post.call_args
        self.assertEqual(call_args[0], "https://api.brightdata.com/request")
        self.assertEqual(call_kwargs["headers"]["Authorization"], "Bearer test-key-123")
        self.assertEqual(call_kwargs["json"]["zone"], "custom_serp")
        self.assertIn("Bright Data SERP API", res)
        self.assertIn("Bright Data Result", res)
        self.assertIn("https://brightdata.com/example", res)
        self.assertIn("Example description from Bright Data", res)

  def test_brightdata_web_search_empty(self):
    from unittest.mock import patch, MagicMock

    fake_response = MagicMock()
    fake_response.json.return_value = {"organic": []}
    fake_response.raise_for_status = MagicMock()

    env = {"BRIGHT_DATA_API_KEY": "test-key-fallback"}
    with patch.dict(os.environ, env, clear=True):
      with patch("requests.post", return_value=fake_response):
        res = tool_search_web("empty query")
        self.assertIn("[Bright Data SERP API] No results found.", res)



if __name__ == "__main__":
  unittest.main()
