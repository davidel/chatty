import json
import logging
import os
from typing import Any, Dict, List, Optional
from chatty.backup import ensure_gitignore_ignores_chatty

logger = logging.getLogger("chatty")

CONFIG_FILE_NAME = "config.json"
LEGACY_MODELS_FILE_NAME = "models.json"


def find_workspace_root() -> str:
  curr = os.path.abspath(os.getcwd())
  visited = set()
  while True:
    visited.add(curr)
    if os.path.exists(os.path.join(curr, ".git")):
      return curr
    parent = os.path.dirname(curr)
    if parent == curr or parent in visited:
      break
    curr = parent
  return os.path.abspath(os.getcwd())


def get_project_chatty_dir(sandbox: Optional[str] = None, create: bool = False) -> Optional[str]:
  """Locates or creates the .chatty/ directory for the current project."""
  if sandbox and isinstance(sandbox, str):
    target_dir = os.path.join(os.path.abspath(sandbox), ".chatty")
    if os.path.isdir(target_dir):
      return target_dir
    if create:
      try:
        os.makedirs(target_dir, exist_ok=True)
        ensure_gitignore_ignores_chatty(os.path.dirname(target_dir))
        return target_dir
      except Exception as e:
        logger.debug(f"Failed to create .chatty directory at {target_dir}: {e}")
        return None
    return None

  candidates = []
  ws_root = find_workspace_root()
  if ws_root:
    candidates.append(os.path.join(os.path.abspath(ws_root), ".chatty"))

  cwd = os.path.abspath(os.getcwd())
  candidates.append(os.path.join(cwd, ".chatty"))

  for cand in candidates:
    if os.path.isdir(cand):
      return cand

  if not create:
    return None

  target_dir = os.path.join(os.path.abspath(ws_root), ".chatty") if ws_root else os.path.join(cwd, ".chatty")
  try:
    os.makedirs(target_dir, exist_ok=True)
    ensure_gitignore_ignores_chatty(os.path.dirname(target_dir))
    return target_dir
  except Exception as e:
    logger.debug(f"Failed to create .chatty directory at {target_dir}: {e}")
    return None


def normalize_models_data(data: Dict[str, Any]) -> Dict[str, Any]:
  """Normalizes model keys and values for task assignments."""
  if not isinstance(data, dict):
    return {}

  normalized: Dict[str, Any] = {}
  for k, v in data.items():
    k_norm = k.strip().lower()
    if k_norm in ("roundtable", "roundtable_models", "roundtable-models"):
      if isinstance(v, list):
        normalized["roundtable_models"] = [str(x).strip() for x in v if str(x).strip()]
      elif isinstance(v, str) and v.strip():
        normalized["roundtable_models"] = [x.strip() for x in v.split(",") if x.strip()]
      continue
    if not isinstance(v, str) or not v.strip():
      continue
    if k_norm in ("main", "model", "chat"):
      normalized["main"] = v.strip()
    elif k_norm in ("oracle", "oracle_model"):
      normalized["oracle"] = v.strip()
    elif k_norm in ("discovery", "discovery_model", "scout"):
      normalized["discovery"] = v.strip()
    elif k_norm in ("roundtable_moderator", "roundtable-moderator", "moderator"):
      normalized["roundtable_moderator"] = v.strip()
    else:
      normalized[k_norm] = v.strip()
  return normalized


def _migrate_legacy_models_if_needed(chatty_dir: str) -> None:
  """Migrates legacy models.json into config.json if present."""
  models_file = os.path.join(chatty_dir, LEGACY_MODELS_FILE_NAME)
  config_file = os.path.join(chatty_dir, CONFIG_FILE_NAME)

  if not os.path.isfile(models_file):
    return

  legacy_models = {}
  try:
    with open(models_file, "r", encoding="utf-8") as f:
      raw = json.load(f)
      if isinstance(raw, dict):
        legacy_models = normalize_models_data(raw)
  except Exception as e:
    logger.debug(f"Error reading legacy {models_file}: {e}")

  config_data: Dict[str, Any] = {"models": {}, "config": {}}
  if os.path.isfile(config_file):
    try:
      with open(config_file, "r", encoding="utf-8") as f:
        loaded = json.load(f)
        if isinstance(loaded, dict):
          config_data = loaded
    except Exception as e:
      logger.debug(f"Error reading existing {config_file}: {e}")

  if not isinstance(config_data.get("models"), dict):
    config_data["models"] = {}
  if not isinstance(config_data.get("config"), dict):
    config_data["config"] = {}

  for k, v in legacy_models.items():
    if k not in config_data["models"]:
      config_data["models"][k] = v

  try:
    with open(config_file, "w", encoding="utf-8") as f:
      json.dump(config_data, f, indent=2)
  except Exception as e:
    logger.error(f"Failed to write migrated config to {config_file}: {e}")
    return

  try:
    os.remove(models_file)
    logger.info(f"Migrated legacy {models_file} into {config_file} and deleted legacy file.")
  except Exception as e:
    logger.debug(f"Failed to delete legacy models file {models_file}: {e}")


def get_project_config(sandbox: Optional[str] = None) -> Dict[str, Any]:
  """Loads the project configuration from .chatty/config.json, handling migration if needed."""
  candidates = []
  if sandbox and isinstance(sandbox, str):
    candidates.append(os.path.join(os.path.abspath(sandbox), ".chatty"))
  ws_root = find_workspace_root()
  if ws_root:
    candidates.append(os.path.join(os.path.abspath(ws_root), ".chatty"))
  candidates.append(os.path.join(os.path.abspath(os.getcwd()), ".chatty"))

  target_dir = None
  for cand in candidates:
    if os.path.isdir(cand):
      target_dir = cand
      break

  if not target_dir:
    return {"models": {}, "config": {}}

  _migrate_legacy_models_if_needed(target_dir)

  config_file = os.path.join(target_dir, CONFIG_FILE_NAME)
  if not os.path.isfile(config_file):
    return {"models": {}, "config": {}}

  try:
    with open(config_file, "r", encoding="utf-8") as f:
      data = json.load(f)
    if not isinstance(data, dict):
      return {"models": {}, "config": {}}

    models_data = data.get("models")
    if not isinstance(models_data, dict):
      models_data = {}
    config_settings = data.get("config")
    if not isinstance(config_settings, dict):
      config_settings = {}

    return {
      "models": normalize_models_data(models_data),
      "config": config_settings,
    }
  except Exception as e:
    logger.debug(f"Error reading {config_file}: {e}")
    return {"models": {}, "config": {}}


def save_project_config(data: Dict[str, Any], sandbox: Optional[str] = None) -> None:
  """Saves full project configuration into .chatty/config.json."""
  chatty_dir = get_project_chatty_dir(sandbox=sandbox, create=True)
  if not chatty_dir:
    return

  _migrate_legacy_models_if_needed(chatty_dir)

  config_file = os.path.join(chatty_dir, CONFIG_FILE_NAME)
  try:
    with open(config_file, "w", encoding="utf-8") as f:
      json.dump(data, f, indent=2)
  except Exception as e:
    logger.error(f"Failed to save project configuration to {config_file}: {e}")


def get_saved_models(sandbox: Optional[str] = None) -> Dict[str, Any]:
  """Loads remembered models for each task from the project's .chatty/config.json."""
  full_config = get_project_config(sandbox=sandbox)
  return full_config.get("models", {})


def save_model_for_task(task: str, model_name: Any, sandbox: Optional[str] = None) -> None:
  """Saves a model selection for a specific task into .chatty/config.json."""
  if not task or model_name is None:
    return

  save_models_for_tasks({task: model_name}, sandbox=sandbox)


def save_models_for_tasks(task_models: Dict[str, Any], sandbox: Optional[str] = None) -> None:
  """Saves multiple model selections for tasks into .chatty/config.json."""
  chatty_dir = get_project_chatty_dir(sandbox=sandbox, create=True)
  if not chatty_dir:
    return

  _migrate_legacy_models_if_needed(chatty_dir)

  full_config = get_project_config(sandbox=sandbox)
  models = full_config.get("models", {})
  if not isinstance(models, dict):
    models = {}

  for task, model_name in task_models.items():
    if model_name is None:
      continue
    task_norm = task.strip().lower()
    if task_norm in ("model", "chat"):
      task_norm = "main"
    elif task_norm == "oracle_model":
      task_norm = "oracle"
    elif task_norm in ("discovery_model", "scout"):
      task_norm = "discovery"
    elif task_norm in ("roundtable", "roundtable_models", "roundtable-models"):
      task_norm = "roundtable_models"
    elif task_norm in ("roundtable_moderator", "roundtable-moderator", "moderator"):
      task_norm = "roundtable_moderator"

    if task_norm == "roundtable_models":
      if isinstance(model_name, list):
        models[task_norm] = [str(x).strip() for x in model_name if str(x).strip()]
      elif isinstance(model_name, str):
        models[task_norm] = [x.strip() for x in model_name.split(",") if x.strip()]
    else:
      models[task_norm] = str(model_name).strip()

  full_config["models"] = models
  save_project_config(full_config, sandbox=sandbox)


def get_saved_config(sandbox: Optional[str] = None) -> Dict[str, Any]:
  """Loads remembered runtime configuration options from the project's .chatty/config.json."""
  full_config = get_project_config(sandbox=sandbox)
  return full_config.get("config", {})


def save_config_value(key: str, value: Any, sandbox: Optional[str] = None) -> None:
  """Saves a runtime configuration setting into .chatty/config.json."""
  if not key:
    return

  save_config_values({key: value}, sandbox=sandbox)


def save_config_values(values: Dict[str, Any], sandbox: Optional[str] = None) -> None:
  """Saves multiple runtime configuration settings into .chatty/config.json."""
  chatty_dir = get_project_chatty_dir(sandbox=sandbox, create=True)
  if not chatty_dir:
    return

  _migrate_legacy_models_if_needed(chatty_dir)

  full_config = get_project_config(sandbox=sandbox)
  config_settings = full_config.get("config", {})
  if not isinstance(config_settings, dict):
    config_settings = {}

  for key, value in values.items():
    if key:
      config_settings[key.strip().lower()] = value

  full_config["config"] = config_settings
  save_project_config(full_config, sandbox=sandbox)
