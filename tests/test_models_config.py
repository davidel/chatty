import json
import os
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from chatty.session import ChatbotSession
from chatty.commands import cmd_model, cmd_oracle, cmd_discovery_model, cmd_config
from chatty.project_config import (
  CONFIG_FILE_NAME,
  LEGACY_MODELS_FILE_NAME,
  get_project_chatty_dir,
  get_project_config,
  get_saved_models,
  save_model_for_task,
  save_models_for_tasks,
  get_saved_config,
  save_config_value,
  save_config_values
)


class TestModelsConfig(unittest.TestCase):

  def setUp(self):
    self.old_cwd = os.getcwd()
    self.temp_dir = tempfile.TemporaryDirectory()
    self.sandbox_dir = self.temp_dir.name

  def tearDown(self):
    try:
      os.chdir(self.old_cwd)
    except Exception:
      pass
    self.temp_dir.cleanup()

  def test_save_and_get_saved_models(self):
    save_model_for_task("main", "model-primary", sandbox=self.sandbox_dir)
    save_model_for_task("oracle", "model-oracle", sandbox=self.sandbox_dir)
    save_model_for_task("discovery", "model-scout", sandbox=self.sandbox_dir)

    saved = get_saved_models(sandbox=self.sandbox_dir)
    self.assertEqual(saved.get("main"), "model-primary")
    self.assertEqual(saved.get("oracle"), "model-oracle")
    self.assertEqual(saved.get("discovery"), "model-scout")

    # Verify config.json structure directly
    config_file = os.path.join(self.sandbox_dir, ".chatty", CONFIG_FILE_NAME)
    self.assertTrue(os.path.exists(config_file))
    with open(config_file, "r", encoding="utf-8") as f:
      data = json.load(f)
    self.assertEqual(data["models"]["main"], "model-primary")
    self.assertEqual(data["models"]["oracle"], "model-oracle")
    self.assertEqual(data["models"]["discovery"], "model-scout")

  def test_roundtable_models_persistence(self):
    save_model_for_task("roundtable_models", ["model-a", "model-b"], sandbox=self.sandbox_dir)
    save_model_for_task("roundtable_moderator", "model-mod", sandbox=self.sandbox_dir)

    saved = get_saved_models(sandbox=self.sandbox_dir)
    self.assertEqual(saved.get("roundtable_models"), ["model-a", "model-b"])
    self.assertEqual(saved.get("roundtable_moderator"), "model-mod")

    # Also test comma-separated string saving
    save_model_for_task("roundtable", "model-c, model-d", sandbox=self.sandbox_dir)
    saved2 = get_saved_models(sandbox=self.sandbox_dir)
    self.assertEqual(saved2.get("roundtable_models"), ["model-c", "model-d"])

  def test_aliases_handling(self):
    chatty_dir = os.path.join(self.sandbox_dir, ".chatty")
    os.makedirs(chatty_dir, exist_ok=True)
    config_file = os.path.join(chatty_dir, CONFIG_FILE_NAME)
    with open(config_file, "w", encoding="utf-8") as f:
      json.dump({
        "models": {
          "chat": "alias-main",
          "oracle_model": "alias-oracle",
          "scout": "alias-discovery"
        },
        "config": {}
      }, f)

    saved = get_saved_models(sandbox=self.sandbox_dir)
    self.assertEqual(saved.get("main"), "alias-main")
    self.assertEqual(saved.get("oracle"), "alias-oracle")
    self.assertEqual(saved.get("discovery"), "alias-discovery")

  def test_migration_from_models_json(self):
    chatty_dir = os.path.join(self.sandbox_dir, ".chatty")
    os.makedirs(chatty_dir, exist_ok=True)
    legacy_file = os.path.join(chatty_dir, LEGACY_MODELS_FILE_NAME)
    with open(legacy_file, "w", encoding="utf-8") as f:
      json.dump({
        "main": "legacy-main-model",
        "oracle": "legacy-oracle-model",
        "discovery": "legacy-discovery-model"
      }, f, indent=2)

    self.assertTrue(os.path.isfile(legacy_file))
    config_file = os.path.join(chatty_dir, CONFIG_FILE_NAME)
    self.assertFalse(os.path.isfile(config_file))

    saved = get_saved_models(sandbox=self.sandbox_dir)
    self.assertEqual(saved.get("main"), "legacy-main-model")
    self.assertEqual(saved.get("oracle"), "legacy-oracle-model")
    self.assertEqual(saved.get("discovery"), "legacy-discovery-model")

    # Legacy file should now be deleted, and config.json should exist
    self.assertFalse(os.path.isfile(legacy_file))
    self.assertTrue(os.path.isfile(config_file))

    with open(config_file, "r", encoding="utf-8") as f:
      data = json.load(f)
    self.assertIn("models", data)
    self.assertEqual(data["models"]["main"], "legacy-main-model")
    self.assertIn("config", data)

  def test_save_and_get_config_settings(self):
    save_config_value("api_timeout", 120.0, sandbox=self.sandbox_dir)
    save_config_value("api_delay", 3.0, sandbox=self.sandbox_dir)

    cfg = get_saved_config(sandbox=self.sandbox_dir)
    self.assertEqual(cfg.get("api_timeout"), 120.0)
    self.assertEqual(cfg.get("api_delay"), 3.0)

  def test_session_attribute_assignment_persists(self):
    session = ChatbotSession(
      provider="ollama",
      model="init-model",
      sandbox=self.sandbox_dir
    )

    session.model = "switched-model"
    session.oracle_model = "switched-oracle"
    session.discovery_model = "switched-discovery"
    session.api_timeout = 95.0

    saved_models = get_saved_models(sandbox=self.sandbox_dir)
    self.assertEqual(saved_models.get("main"), "switched-model")
    self.assertEqual(saved_models.get("oracle"), "switched-oracle")
    self.assertEqual(saved_models.get("discovery"), "switched-discovery")

    saved_cfg = get_saved_config(sandbox=self.sandbox_dir)
    self.assertEqual(saved_cfg.get("api_timeout"), 95.0)

  def test_slash_commands_persist_models_and_config(self):
    session = ChatbotSession(
      provider="ollama",
      model="cmd-model-init",
      models=["cmd-model-init", "alt-model"],
      sandbox=self.sandbox_dir
    )

    self.assertTrue(cmd_model(session, "alt-model"))
    self.assertTrue(cmd_oracle(session, "expert-oracle"))
    self.assertTrue(cmd_discovery_model(session, "fast-discovery"))
    self.assertTrue(cmd_config(session, "api_timeout=150"))

    saved = get_saved_models(sandbox=self.sandbox_dir)
    self.assertEqual(saved.get("main"), "alt-model")
    self.assertEqual(saved.get("oracle"), "expert-oracle")
    self.assertEqual(saved.get("discovery"), "fast-discovery")

    saved_cfg = get_saved_config(sandbox=self.sandbox_dir)
    self.assertEqual(saved_cfg.get("api_timeout"), 150.0)

  @patch("chatty.cli.ChatbotSession")
  def test_cli_reuses_saved_models_when_flags_omitted(self, mock_session_class):
    mock_instance = MagicMock()
    mock_session_class.return_value.__enter__.return_value = mock_instance

    save_model_for_task("main", "saved-main", sandbox=self.sandbox_dir)
    save_model_for_task("oracle", "saved-oracle", sandbox=self.sandbox_dir)
    save_model_for_task("discovery", "saved-discovery", sandbox=self.sandbox_dir)
    save_config_value("api_timeout", 88.0, sandbox=self.sandbox_dir)

    from chatty.cli import main
    with patch("sys.argv", ["chatty", "--sandbox", self.sandbox_dir, "--headless"]):
      main()

    call_kwargs = mock_session_class.call_args[1]
    self.assertEqual(call_kwargs.get("model"), "saved-main")
    self.assertEqual(call_kwargs.get("oracle_model"), "saved-oracle")
    self.assertEqual(call_kwargs.get("discovery_model"), "saved-discovery")
    self.assertEqual(call_kwargs.get("api_timeout"), 88.0)

  @patch("chatty.cli.ChatbotSession")
  def test_cli_flags_override_saved_models_and_config(self, mock_session_class):
    mock_instance = MagicMock()
    mock_session_class.return_value.__enter__.return_value = mock_instance

    save_model_for_task("main", "saved-main", sandbox=self.sandbox_dir)
    save_model_for_task("oracle", "saved-oracle", sandbox=self.sandbox_dir)
    save_model_for_task("discovery", "saved-discovery", sandbox=self.sandbox_dir)
    save_config_value("api_timeout", 88.0, sandbox=self.sandbox_dir)

    from chatty.cli import main
    with patch("sys.argv", [
      "chatty",
      "--sandbox", self.sandbox_dir,
      "--model", "cli-override-main",
      "--oracle-model", "cli-override-oracle",
      "--discovery-model", "cli-override-discovery",
      "--api-timeout", "42.0",
      "--headless"
    ]):
      main()

    call_kwargs = mock_session_class.call_args[1]
    self.assertEqual(call_kwargs.get("model"), "cli-override-main")
    self.assertEqual(call_kwargs.get("oracle_model"), "cli-override-oracle")
    self.assertEqual(call_kwargs.get("discovery_model"), "cli-override-discovery")
    self.assertEqual(call_kwargs.get("api_timeout"), 42.0)

    saved = get_saved_models(sandbox=self.sandbox_dir)
    self.assertEqual(saved.get("main"), "cli-override-main")
    self.assertEqual(saved.get("oracle"), "cli-override-oracle")
    self.assertEqual(saved.get("discovery"), "cli-override-discovery")
