import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from chatty.roundtable import (
  PointStatus,
  RoundTablePoint,
  _extract_json_block,
  _parse_structured_json,
  _format_points_for_prompt,
  _format_points_table,
  build_moderator_decomposition_prompt,
  build_expert_system_prompt,
  build_moderator_reconciliation_prompt,
  build_moderator_synthesis_prompt,
  _format_audit_log,
  _run_expert_turn,
  run_roundtable,
)
from chatty.session import ChatbotSession
from chatty.commands import (
  cmd_roundtable,
  cmd_roundtable_models,
  cmd_roundtable_moderator,
  cmd_roundtable_log,
)
from chatty.tools.registry import handle_ask_roundtable


class TestRoundTableDataStructures(unittest.TestCase):

  def test_roundtable_point_defaults_and_dict(self):
    pt = RoundTablePoint(
      id="P1",
      statement="Use sqlite for local indexing",
      rationale="Zero network dependency"
    )
    self.assertEqual(pt.status, PointStatus.PROPOSED)
    self.assertEqual(pt.counterexamples, [])
    self.assertEqual(pt.tradeoff, "")

    d = pt.to_dict()
    self.assertEqual(d["id"], "P1")
    self.assertEqual(d["statement"], "Use sqlite for local indexing")
    self.assertEqual(d["status"], "PROPOSED")

  def test_extract_json_block_fenced(self):
    raw = 'Here is the result:\n```json\n{"points": [{"id": "P1"}]}\n```\nDone.'
    extracted = _extract_json_block(raw)
    self.assertEqual(extracted, '{"points": [{"id": "P1"}]}')

  def test_extract_json_block_braces(self):
    raw = 'Leading text {"key": "value"} trailing text'
    extracted = _extract_json_block(raw)
    self.assertEqual(extracted, '{"key": "value"}')

  def test_parse_structured_json_with_repair(self):
    # Malformed JSON with missing quote
    raw = '{"points": [{"id": "P1", "statement": "test"}]'
    parsed = _parse_structured_json(raw)
    self.assertIsNotNone(parsed)
    self.assertIn("points", parsed)
    self.assertEqual(parsed["points"][0]["id"], "P1")

  def test_format_points_for_prompt(self):
    points = [
      RoundTablePoint(id="P1", statement="Stmt 1", status=PointStatus.CONFIRMED, rationale="Rat 1"),
      RoundTablePoint(id="P2", statement="Stmt 2", status=PointStatus.CONTESTED, counterexamples=["Fails on None"]),
      RoundTablePoint(id="P3", statement="Stmt 3", status=PointStatus.SPLIT, tradeoff="Speed vs Memory"),
    ]
    formatted = _format_points_for_prompt(points)
    self.assertIn("- **P1** [CONFIRMED]: Stmt 1", formatted)
    self.assertIn("*Rationale:* Rat 1", formatted)
    self.assertIn("- **P2** [CONTESTED]: Stmt 2", formatted)
    self.assertIn("*Counterexamples noted:* Fails on None", formatted)
    self.assertIn("- **P3** [SPLIT]: Stmt 3", formatted)
    self.assertIn("*Trade-off / Dissent:* Speed vs Memory", formatted)

  def test_format_points_table(self):
    points = [
      RoundTablePoint(id="P1", statement="Stmt 1", status=PointStatus.CONFIRMED),
      RoundTablePoint(id="P2", statement="Stmt 2", status=PointStatus.REVISED),
    ]
    table = _format_points_table(points)
    self.assertEqual(len(table.rows), 2)


class TestRoundTablePrompts(unittest.TestCase):

  def test_moderator_prompts(self):
    decomp = build_moderator_decomposition_prompt("How to design caching?")
    self.assertIn("How to design caching?", decomp)
    self.assertIn("P1", decomp)

    pts = [RoundTablePoint(id="P1", statement="Test")]
    reconcile = build_moderator_reconciliation_prompt(pts, 1, 3, [])
    self.assertIn("Round 1/3", reconcile)

    reconcile_final = build_moderator_reconciliation_prompt(pts, 3, 3, [])
    self.assertIn("FINAL ROUND RULE", reconcile_final)
    self.assertIn("SPLIT", reconcile_final)

    synth = build_moderator_synthesis_prompt("Query", pts, 2)
    self.assertIn("ORIGINAL QUERY: Query", synth)
    self.assertIn("ROUNDS CONDUCTED: 2", synth)

  def test_expert_system_prompt(self):
    prompt = build_expert_system_prompt(1, 3, "qwen2.5-coder")
    self.assertIn("Expert 1 of 3", prompt)
    self.assertIn("qwen2.5-coder", prompt)
    self.assertIn("ANTI-SYCOPHANCY", prompt)
    self.assertIn("CONFIRMED", prompt)
    self.assertIn("CONTESTED", prompt)


class TestRoundTableWorkflow(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.temp_dir = tempfile.TemporaryDirectory()
    self.sandbox_dir = self.temp_dir.name
    self.session = ChatbotSession(
      provider="ollama",
      model="main-model",
      roundtable_models=["expert-1", "expert-2"],
      roundtable_moderator="moderator-model",
      sandbox=self.sandbox_dir,
      headless=True
    )

  def tearDown(self):
    try:
      os.chdir(self.old_cwd)
    except Exception:
      pass
    self.temp_dir.cleanup()

  @patch("chatty.roundtable._call_llm_stream")
  def test_run_roundtable_full_consensus_early_exit(self, mock_call_llm):
    # Step 1: Moderator decomposition returns P1 and P2
    decomp_resp = json.dumps({
      "points": [
        {"id": "P1", "statement": "Use threading for IO", "rationale": "High throughput"},
        {"id": "P2", "statement": "Use global lock", "rationale": "Thread safety"}
      ]
    })

    # Step 2: Expert 1 reviews: P1 confirmed, P2 contested
    exp1_resp = json.dumps({
      "reviews": [
        {"point_id": "P1", "verdict": "CONFIRMED", "verification_rationale": "IO bound works well in threads"},
        {"point_id": "P2", "verdict": "CONTESTED", "counterexample": "Global lock causes bottleneck", "suggested_revision": "Use fine-grained locks"}
      ]
    })

    # Step 3: Expert 2 reviews: supports Expert 1
    exp2_resp = json.dumps({
      "reviews": [
        {"point_id": "P1", "verdict": "CONFIRMED", "verification_rationale": "Verified python GIL release in IO"},
        {"point_id": "P2", "verdict": "CONTESTED", "counterexample": "Deadlocks possible under heavy load"}
      ]
    })

    # Step 4: Moderator reconciles Round 1: P1 is CONFIRMED, P2 revised to P2.1
    reconcile_resp_1 = json.dumps({
      "points": [
        {"id": "P1", "statement": "Use threading for IO", "status": "CONFIRMED", "rationale": "Both experts verified"},
        {"id": "P2", "statement": "Use fine-grained locks", "status": "REVISED", "rationale": "Addressed global lock bottleneck"}
      ]
    })

    # Round 2: Experts both confirm P1 and P2
    exp1_resp_2 = json.dumps({
      "reviews": [
        {"point_id": "P1", "verdict": "CONFIRMED", "verification_rationale": "Still confirmed"},
        {"point_id": "P2", "verdict": "CONFIRMED", "verification_rationale": "Fine-grained locking verified"}
      ]
    })
    exp2_resp_2 = json.dumps({
      "reviews": [
        {"point_id": "P1", "verdict": "CONFIRMED", "verification_rationale": "Still confirmed"},
        {"point_id": "P2", "verdict": "CONFIRMED", "verification_rationale": "Lock hierarchy prevents deadlock"}
      ]
    })

    # Moderator reconciles Round 2: All CONFIRMED
    reconcile_resp_2 = json.dumps({
      "points": [
        {"id": "P1", "statement": "Use threading for IO", "status": "CONFIRMED", "rationale": "Consensus"},
        {"id": "P2", "statement": "Use fine-grained locks", "status": "CONFIRMED", "rationale": "Consensus"}
      ]
    })

    # Final synthesis
    synthesis_resp = "### Final Technical Consensus\nAll points agreed upon."

    mock_call_llm.side_effect = [
      (decomp_resp, [], ""),
      (exp1_resp, [], "thinking 1"),
      (exp2_resp, [], "thinking 2"),
      (reconcile_resp_1, [], ""),
      (exp1_resp_2, [], "thinking 3"),
      (exp2_resp_2, [], "thinking 4"),
      (reconcile_resp_2, [], ""),
      (synthesis_resp, [], ""),
    ]

    result = run_roundtable(
      self.session,
      query="How should we implement concurrency?",
      max_rounds=3
    )

    self.assertIn("Final Technical Consensus", result)
    # Check that audit log file was written
    audit_file = os.path.join(self.sandbox_dir, ".chatty", "roundtable_last.md")
    self.assertTrue(os.path.isfile(audit_file))
    with open(audit_file, "r", encoding="utf-8") as f:
      audit_content = f.read()
    self.assertIn("Round Table Deliberation Audit Log", audit_content)
    self.assertIn("Use threading for IO", audit_content)
    self.assertIn("Use fine-grained locks", audit_content)

  @patch("chatty.roundtable._call_llm_stream")
  def test_run_roundtable_split_tradeoff_on_max_rounds(self, mock_call_llm):
    # Decomposition
    decomp_resp = json.dumps({
      "points": [
        {"id": "P1", "statement": "AsyncIO vs Threads"}
      ]
    })
    # Expert 1 favors AsyncIO
    exp1_resp = json.dumps({
      "reviews": [
        {"point_id": "P1", "verdict": "CONTESTED", "counterexample": "Threads waste too much stack memory"}
      ]
    })
    # Expert 2 favors Threads
    exp2_resp = json.dumps({
      "reviews": [
        {"point_id": "P1", "verdict": "CONTESTED", "counterexample": "AsyncIO introduces color function complexity"}
      ]
    })
    # Reconcile on max round (round 1 of 1): marks as SPLIT
    reconcile_resp = json.dumps({
      "points": [
        {"id": "P1", "statement": "AsyncIO vs Threads", "status": "SPLIT", "tradeoff": "Exp 1: Memory efficiency vs Exp 2: Simplicity"}
      ]
    })
    synthesis_resp = "Trade-off summary."

    mock_call_llm.side_effect = [
      (decomp_resp, [], ""),
      (exp1_resp, [], ""),
      (exp2_resp, [], ""),
      (reconcile_resp, [], ""),
      (synthesis_resp, [], ""),
    ]

    result = run_roundtable(
      self.session,
      query="AsyncIO vs Threads?",
      max_rounds=1
    )
    self.assertEqual(result, synthesis_resp)
    audit_file = os.path.join(self.sandbox_dir, ".chatty", "roundtable_last.md")
    self.assertTrue(os.path.isfile(audit_file))
    with open(audit_file, "r", encoding="utf-8") as f:
      content = f.read()
    self.assertIn("SPLIT", content)
    self.assertIn("Memory efficiency", content)

  @patch("chatty.roundtable._call_llm_stream")
  def test_run_roundtable_fail_fast_aborts_on_api_error(self, mock_call_llm):
    decomp_resp = json.dumps({
      "points": [{"id": "P1", "statement": "Assertion"}]
    })
    # Step 1: decomp succeeds; Step 2: expert 1 raises 403 error
    mock_call_llm.side_effect = [
      (decomp_resp, [], ""),
      RuntimeError("Error calling model 'expert-1': 403 Forbidden: Model not available in region"),
    ]

    result = run_roundtable(
      self.session,
      query="Test fail fast",
      max_rounds=2
    )

    self.assertIn("Round Table aborted", result)
    self.assertIn("403 Forbidden", result)
    # Check that mock was only called twice (decomposition + expert 1 abort)
    self.assertEqual(mock_call_llm.call_count, 2)
    # Verify audit log recorded the abort
    audit_file = os.path.join(self.sandbox_dir, ".chatty", "roundtable_last.md")
    self.assertTrue(os.path.isfile(audit_file))
    with open(audit_file, "r", encoding="utf-8") as f:
      content = f.read()
    self.assertIn("Round Table aborted", content)
    self.assertIn("403 Forbidden", content)

  @patch("chatty.roundtable._call_llm_stream")
  def test_expert_turn_tool_limit_synthesis_nudge(self, mock_call_llm):
    # Simulate default 10 tool loops followed by synthesis
    tool_call_dummy = [{
      "id": "tc1",
      "type": "function",
      "function": {"name": "read_file", "arguments": json.dumps({"path": "foo.txt"})},
    }]
    review_json = json.dumps({
      "reviews": [{"point_id": "P1", "verdict": "CONFIRMED", "verification_rationale": "Verified"}]
    })

    # First 10 calls return tool_calls, 11th call (synthesis with tools=None) returns review_json
    mock_call_llm.side_effect = [("", tool_call_dummy, "thinking")] * 10 + [
      (review_json, [], "final thinking"),
    ]

    with patch.object(self.session, "execute_subagent_tools", return_value=[{"role": "tool", "content": "file contents"}]):
      review = _run_expert_turn(
        session=self.session,
        expert_idx=1,
        total_experts=2,
        expert_model="expert-1",
        query="Verify foo",
        points=[RoundTablePoint(id="P1", statement="Check foo", status=PointStatus.PROPOSED)],
        round_num=1,
        prior_expert_critiques=[],
      )

    self.assertEqual(mock_call_llm.call_count, 11)
    # Check that final call was made with tools=None
    last_call_kwargs = mock_call_llm.call_args_list[-1].kwargs
    self.assertIsNone(last_call_kwargs.get("tools"))
    # Check that synthesis nudge was injected in messages
    final_messages = last_call_kwargs.get("messages", [])
    self.assertTrue(any(m.get("content") and "Tool investigation limit reached" in m["content"] for m in final_messages))
    self.assertEqual(len(review["reviews"]), 1)
    self.assertEqual(review["reviews"][0]["verdict"], "CONFIRMED")

  @patch("builtins.input", return_value="y")
  @patch("chatty.roundtable._call_llm_stream")
  def test_expert_turn_interactive_continuation_approved(self, mock_call_llm, mock_input):
    self.session.headless = False
    tool_call_dummy = [{
      "id": "tc1",
      "type": "function",
      "function": {"name": "read_file", "arguments": json.dumps({"path": "foo.txt"})},
    }]
    review_json = json.dumps({
      "reviews": [{"point_id": "P1", "verdict": "CONFIRMED"}]
    })

    # 10 loops initially, then user approves 5 more -> 11th loop runs, 12th returns final review
    mock_call_llm.side_effect = [("", tool_call_dummy, "")] * 11 + [
      (review_json, [], ""),
    ]

    with patch.object(self.session, "execute_subagent_tools", return_value=[{"role": "tool", "content": "file contents"}]):
      review = _run_expert_turn(
        session=self.session,
        expert_idx=1,
        total_experts=2,
        expert_model="expert-1",
        query="Verify foo",
        points=[RoundTablePoint(id="P1", statement="Check foo", status=PointStatus.PROPOSED)],
        round_num=1,
        prior_expert_critiques=[],
      )

    self.assertEqual(mock_call_llm.call_count, 12)
    self.assertEqual(mock_input.call_count, 1)
    self.assertEqual(len(review["reviews"]), 1)

  def test_execute_subagent_tools_permissions(self):
    tool_calls = [
      {"id": "call_1", "function": {"name": "read_file", "arguments": '{"path": "test.txt"}'}},
      {"id": "call_2", "function": {"name": "run_shell_command", "arguments": '{"command": "rm -rf /"}'}},
    ]
    with patch("chatty.llm.execute_tool", return_value="read ok"):
      results = self.session.execute_subagent_tools(
        tool_calls,
        allowed_tools={"read_file"},
        log_label="Test subagent"
      )

    self.assertEqual(len(results), 2)
    self.assertEqual(results[0]["content"], "read ok")
    self.assertIn("Error: Tool 'run_shell_command' is not permitted", results[1]["content"])


class TestRoundTableCommandsAndTool(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.temp_dir = tempfile.TemporaryDirectory()
    self.sandbox_dir = self.temp_dir.name
    self.session = ChatbotSession(
      provider="ollama",
      model="cmd-test-model",
      sandbox=self.sandbox_dir,
      headless=True
    )

  def tearDown(self):
    try:
      os.chdir(self.old_cwd)
    except Exception:
      pass
    self.temp_dir.cleanup()

  def test_cmd_roundtable_models_and_moderator(self):
    self.assertTrue(cmd_roundtable_models(self.session, "m1, m2, m3"))
    self.assertEqual(self.session.get_roundtable_models(), ["m1", "m2", "m3"])

    self.assertTrue(cmd_roundtable_moderator(self.session, "mod-expert"))
    self.assertEqual(self.session.get_roundtable_moderator(), "mod-expert")

  @patch("chatty.roundtable.run_roundtable")
  def test_cmd_roundtable_and_tool(self, mock_run_rt):
    mock_run_rt.return_value = "Synthesized Consensus"

    # Test /roundtable slash command
    self.assertTrue(cmd_roundtable(self.session, "Test question"))
    mock_run_rt.assert_called_with(
      self.session,
      "Test question",
      models=None,
      moderator=None,
      max_rounds=3,
      relevant_files=None,
      context=None
    )
    self.assertEqual(len(self.session.messages), 2)
    self.assertIn("Synthesized Consensus", self.session.messages[0]["content"])

    # Test tool handler with relevant_files and context
    tool_res = handle_ask_roundtable({
      "query": "Tool question",
      "max_rounds": 2,
      "relevant_files": ["src/app.py"],
      "context": "Background note"
    }, self.session)
    self.assertEqual(tool_res, "Synthesized Consensus")
    mock_run_rt.assert_called_with(
      self.session,
      "Tool question",
      models=None,
      moderator=None,
      max_rounds=2,
      relevant_files=["src/app.py"],
      context="Background note"
    )

  def test_cmd_roundtable_log(self):
    chatty_dir = os.path.join(self.sandbox_dir, ".chatty")
    os.makedirs(chatty_dir, exist_ok=True)
    log_file = os.path.join(chatty_dir, "roundtable_last.md")
    with open(log_file, "w", encoding="utf-8") as f:
      f.write("# Previous Audit Log\nDetails here.")

    # Should read and print without errors
    self.assertTrue(cmd_roundtable_log(self.session, ""))

  def test_show_status_with_roundtable(self):
    # Verifies that show_status() executes cleanly on real ChatbotSession without NameError
    self.session.show_status()

  def test_roundtable_custom_max_tool_calls(self):
    self.session.config.roundtable_max_tool_calls = 3
    tool_call_dummy = [{
      "id": "tc1",
      "type": "function",
      "function": {"name": "read_file", "arguments": json.dumps({"path": "foo.txt"})},
    }]
    review_json = json.dumps({
      "reviews": [{"point_id": "P1", "verdict": "CONFIRMED"}]
    })

    with patch("chatty.roundtable._call_llm_stream") as mock_call_llm, \
         patch.object(self.session, "execute_subagent_tools", return_value=[{"role": "tool", "content": "contents"}]):
      mock_call_llm.side_effect = [("", tool_call_dummy, "")] * 3 + [(review_json, [], "")]
      review = _run_expert_turn(
        session=self.session,
        expert_idx=1,
        total_experts=2,
        expert_model="expert-1",
        query="Verify custom max",
        points=[RoundTablePoint(id="P1", statement="Custom max", status=PointStatus.PROPOSED)],
        round_num=1,
        prior_expert_critiques=[],
      )
      self.assertEqual(mock_call_llm.call_count, 4)

  def test_call_model_stream_status_display(self):
    # Tests that call_model_stream executes and tracks thinking/output tokens and tool calls
    chunk1 = MagicMock()
    chunk1.choices = [MagicMock(delta=MagicMock(content=None, tool_calls=None, reasoning="Thinking deep thoughts..."))]
    chunk1.usage = None
    chunk1.model_extra = None

    chunk2 = MagicMock()
    chunk2.choices = [MagicMock(delta=MagicMock(content="Here is the output.", tool_calls=None, reasoning=None))]
    chunk2.usage = None
    chunk2.model_extra = None

    with patch.object(self.session, "_create_completion", return_value=[chunk1, chunk2]):
      content, tool_calls, reasoning = self.session.call_model_stream(
        model_id="expert-1",
        messages=[{"role": "user", "content": "hello"}],
        fail_fast=True,
        tool_calls_count=2
      )
      self.assertEqual(content, "Here is the output.")
      self.assertEqual(reasoning, "Thinking deep thoughts...")
      self.assertEqual(tool_calls, [])
      self.assertIn("expert-1", self.session.model_usage)

  def test_roundtable_tool_cache_memoization(self):
    # Verifies that duplicate tool calls across expert subagents hit the tool_cache
    tool_cache = {}
    tool_call = [{"id": "c1", "function": {"name": "read_file", "arguments": '{"path": "test.txt"}'}}]

    with patch("chatty.llm.execute_tool", return_value="hello from disk") as mock_exec:
      # First execution: cache miss, executes tool
      res1 = self.session.execute_subagent_tools(
        tool_call,
        allowed_tools={"read_file"},
        tool_cache=tool_cache
      )
      self.assertEqual(mock_exec.call_count, 1)
      self.assertEqual(res1[0]["content"], "hello from disk")

      # Second execution with same tool and args: cache hit, mock_exec not called again
      res2 = self.session.execute_subagent_tools(
        tool_call,
        allowed_tools={"read_file"},
        tool_cache=tool_cache
      )
      self.assertEqual(mock_exec.call_count, 1)
      self.assertEqual(res2[0]["content"], "hello from disk")

  def test_roundtable_evidence_ledger_and_initial_context(self):
    # Tests that initial_context (relevant_files and context) and evidence_ledger are injected into expert prompts
    dummy_file = os.path.join(self.sandbox_dir, "auth.py")
    with open(dummy_file, "w", encoding="utf-8") as f:
      f.write("def verify_jwt(): pass")

    tool_call_dummy = [{
      "id": "tc1",
      "type": "function",
      "function": {"name": "read_file", "arguments": json.dumps({"path": "auth.py"})},
    }]
    review_json = json.dumps({
      "reviews": [{"point_id": "P1", "verdict": "CONFIRMED"}]
    })

    evidence_ledger = []
    tool_cache = {}

    with patch("chatty.roundtable._call_llm_stream") as mock_call_llm, \
         patch.object(self.session, "execute_subagent_tools", return_value=[{"role": "tool", "content": "def verify_jwt(): pass"}]):
      mock_call_llm.side_effect = [
        ("", tool_call_dummy, ""),
        (review_json, [], ""),
      ]

      review = _run_expert_turn(
        session=self.session,
        expert_idx=1,
        total_experts=2,
        expert_model="expert-1",
        query="Check auth",
        points=[RoundTablePoint(id="P1", statement="Verify token", status=PointStatus.PROPOSED)],
        round_num=1,
        prior_expert_critiques=[],
        initial_context="BACKGROUND CONTEXT / NOTES:\nSpecial auth rule",
        evidence_ledger=evidence_ledger,
        tool_cache=tool_cache,
      )

      # Evidence ledger should have recorded the read_file call
      self.assertEqual(len(evidence_ledger), 1)
      self.assertEqual(evidence_ledger[0]["tool"], "read_file")
      self.assertIn("verify_jwt", evidence_ledger[0]["summary"])

      # First call to model should contain the initial_context
      first_call_msgs = mock_call_llm.call_args_list[0].kwargs["messages"]
      self.assertTrue(any("Special auth rule" in m.get("content", "") for m in first_call_msgs))
