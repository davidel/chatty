"""Backward-compatibility module for models_config.

All project configuration management has been unified in chatty.project_config.
"""

from chatty.project_config import (
  CONFIG_FILE_NAME,
  LEGACY_MODELS_FILE_NAME as MODELS_FILE_NAME,
  find_workspace_root,
  get_project_chatty_dir,
  get_project_config,
  save_project_config,
  get_saved_models,
  save_model_for_task,
  save_models_for_tasks,
  get_saved_config,
  save_config_value,
  save_config_values,
)

__all__ = [
  "CONFIG_FILE_NAME",
  "MODELS_FILE_NAME",
  "find_workspace_root",
  "get_project_chatty_dir",
  "get_project_config",
  "save_project_config",
  "get_saved_models",
  "save_model_for_task",
  "save_models_for_tasks",
  "get_saved_config",
  "save_config_value",
  "save_config_values",
]
