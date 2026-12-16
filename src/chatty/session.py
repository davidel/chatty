import contextlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
import weakref
from typing import List, Dict, Any, Tuple, Optional, Set
from dataclasses import dataclass, field

from chatty.repo_map import RepoMap
from chatty.runner import SubprocessRunner, cleanup_resources
from chatty.llm import LLMMixin, fetch_available_models
from chatty.profiles import get_profile, AgentProfile


import openai
from rich.console import Console, Group
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.live import Live
from rich.text import Text
from rich.columns import Columns
from rich.markup import escape

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.styles import Style
from prompt_toolkit.completion import Completer, Completion, PathCompleter
from prompt_toolkit.document import Document

from chatty.utils import (
  truncate_output,
  get_ollama_models,
  load_system_prompt_from_file,
  parse_frontmatter,
  record_command_binaries,
  sanitize_tool_output,
  repair_json,
  print_diff
)
from chatty.tools import execute_tool, TOOLS_SCHEMA
from chatty.safety import validate_command_safety, active_session_var
from chatty.commands import COMMANDS

logger = logging.getLogger("chatty")
console = Console()


class CachedList(list):
  """A list subclass that triggers a callback when mutated in place."""

  def __init__(self, *args, on_change=None, **kwargs):
    if len(args) == 1 and isinstance(args[0], list) and not kwargs:
      super().__init__(args[0])
    else:
      super().__init__(*args, **kwargs)
    self.on_change = on_change

  def _trigger(self):
    if self.on_change:
      self.on_change()

  def append(self, item):
    super().append(item)
    self._trigger()

  def extend(self, iterable):
    super().extend(iterable)
    self._trigger()

  def insert(self, index, item):
    super().insert(index, item)
    self._trigger()

  def remove(self, item):
    super().remove(item)
    self._trigger()

  def pop(self, index=-1):
    val = super().pop(index)
    self._trigger()
    return val

  def clear(self):
    super().clear()
    self._trigger()

  def sort(self, *args, **kwargs):
    super().sort(*args, **kwargs)
    self._trigger()

  def reverse(self):
    super().reverse()
    self._trigger()

  def __setitem__(self, key, value):
    super().__setitem__(key, value)
    self._trigger()

  def __delitem__(self, key):
    super().__delitem__(key)
    self._trigger()

  def __iadd__(self, other):
    res = super().__iadd__(other)
    self._trigger()
    return res

  def __imul__(self, other):
    res = super().__imul__(other)
    self._trigger()
    return res


@dataclass
class SessionConfig:
  provider: str
  model: str
  oracle_model: Optional[str] = None
  context_size: int = 8192
  sandbox: str = "./sandbox"
  api_key: Optional[str] = None
  url: Optional[str] = None
  max_loops: int = 20
  system_prompt_override: Optional[str] = None
  prompt_mode: str = "replace"
  skills_paths: List[str] = field(default_factory=list)
  ondemand_skills_paths: List[str] = field(default_factory=list)
  max_read_chars: int = 40000
  max_grep_results: int = 100
  max_command_chars: int = 16000
  max_history_tool_chars: int = 1000
  history_keep_messages: int = 4
  max_url_chars: int = 24000
  max_dir_items: int = 200
  static_skills: Optional[bool] = None
  prompt_caching: bool = False
  headless: bool = False
  auto_approve: bool = False
  autosave_interval: int = 60
  god_mode: bool = False
  whitelist: List[str] = field(default_factory=list)
  models: List[str] = field(default_factory=list)
  max_thinking_chars: int = 12000
  max_thinking_leeway_chars: int = 2000
  api_delay: float = 2.5
  api_timeout: float = 90.0
  oracle_timeout: float = 180.0
  profile: str = "coder"
  discovery_timeout: Optional[float] = None
  repo_map: Optional[bool] = None
  repo_map_tokens: int = 1024
  discovery_model: Optional[str] = None
  discovery_loops: int = 50
  roundtable_models: List[str] = field(default_factory=list)
  roundtable_moderator: Optional[str] = None
  roundtable_timeout: float = 120.0
  roundtable_max_tool_calls: int = 10
  roundtable_refresh_interval: float = 2.5
  backend: str = "auto"
  docker_image: Optional[str] = None
  docker_base_image: Optional[str] = None
  dockerfile: Optional[str] = None
  docker_build: bool = False
  docker_host: Optional[str] = None
  docker_network: Optional[str] = None
  docker_reset: bool = False
  docker_persistent: bool = True
  docker_auth_proxy: bool = True
  docker_auth_proxy_rw_urls: Optional[str] = None
  bwrap_overlay: bool = True
  bwrap_reset: bool = False
  sandbox_specified: bool = False
  mcp_config: Optional[str] = None
  enable_mcp: bool = True


from chatty.ui import LazyMarkdown, optional_live, ChattyCompleter, LiveScreenLayout
from chatty.project_config import (
  find_workspace_root,
  get_saved_models,
  save_model_for_task,
  save_models_for_tasks,
  get_saved_config,
  save_config_value,
  save_config_values
)
from chatty.config_specs import CONFIG_SPECS


def resolve_path(path_str: str, workspace_root: str) -> str:
  path_str = path_str.strip()
  if path_str.startswith("/"):
    return path_str
  elif path_str.startswith("~/"):
    return os.path.expanduser(path_str)
  else:
    return os.path.abspath(os.path.join(workspace_root, path_str))


def parse_manifest_entries(manifest_path: str, workspace_root: str, seen_configs=None) -> List[Dict[str, Any]]:
  if seen_configs is None:
    seen_configs = set()
  abs_manifest_path = os.path.abspath(manifest_path)
  if abs_manifest_path in seen_configs:
    return []
  seen_configs.add(abs_manifest_path)
  if not os.path.exists(abs_manifest_path):
    return []
  try:
    with open(abs_manifest_path, "r", encoding="utf-8") as f:
      config = json.load(f)
  except Exception:
    return []
  local_entries = []
  inherits = config.get("inherits", [])
  if isinstance(inherits, list):
    for item in inherits:
      if isinstance(item, dict) and "path" in item:
        inherited_manifest = resolve_path(item["path"], workspace_root)
        inherited_entries = parse_manifest_entries(inherited_manifest, workspace_root, seen_configs)
        for entry in inherited_entries:
          include_only = item.get("include_only")
          exclude = item.get("exclude")
          name = entry.get("name")
          if name:
            if include_only and not any(re.match(p, name) for p in include_only):
              continue
            if exclude and any(re.match(p, name) for p in exclude):
              continue
          local_entries.append(entry)
  entries = config.get("entries", [])
  if isinstance(entries, list):
    for entry in entries:
      if isinstance(entry, dict) and "path" in entry:
        resolved_path_val = resolve_path(entry["path"], workspace_root)
        local_entries.append({
          "path": resolved_path_val,
          "exclude": entry.get("exclude"),
          "include_only": entry.get("include_only")
        })
      elif isinstance(entry, str):
        local_entries.append({
          "path": resolve_path(entry, workspace_root)
        })
  return local_entries


def load_skill_from_dir(skill_dir: str) -> Optional[Dict[str, Any]]:
  if not os.path.isdir(skill_dir):
    return None
  skill_md_path = os.path.join(skill_dir, "SKILL.md")
  if not os.path.exists(skill_md_path):
    return None
  try:
    with open(skill_md_path, 'r', encoding='utf-8', errors='ignore') as f:
      content = f.read()
    meta, body = parse_frontmatter(content)
    if "name" not in meta:
      meta["name"] = os.path.basename(skill_dir)
    return {
      "metadata": meta,
      "body": body,
      "path": skill_dir
    }
  except Exception:
    return None


def scan_skills_directory(skills_dir: str, include_only=None, exclude=None) -> List[Dict[str, Any]]:
  skills = []
  if not os.path.exists(skills_dir) or not os.path.isdir(skills_dir):
    return skills
  try:
    for item in os.listdir(skills_dir):
      item_path = os.path.join(skills_dir, item)
      if os.path.isdir(item_path):
        if include_only and not any(re.match(p, item) for p in include_only):
          continue
        if exclude and any(re.match(p, item) for p in exclude):
          continue
        skill = load_skill_from_dir(item_path)
        if skill:
          skills.append(skill)
  except Exception:
    pass
  return skills


def scan_plugins_directory(plugins_dir: str, include_only=None, exclude=None) -> List[Dict[str, Any]]:
  skills = []
  if not os.path.exists(plugins_dir) or not os.path.isdir(plugins_dir):
    return skills
  try:
    for item in os.listdir(plugins_dir):
      plugin_path = os.path.join(plugins_dir, item)
      if os.path.isdir(plugin_path):
        plugin_json_path = os.path.join(plugin_path, "plugin.json")
        if os.path.exists(plugin_json_path):
          if include_only and not any(re.match(p, item) for p in include_only):
            continue
          if exclude and any(re.match(p, item) for p in exclude):
            continue
          plugin_skills_dir = os.path.join(plugin_path, "skills")
          if os.path.exists(plugin_skills_dir) and os.path.isdir(plugin_skills_dir):
            skills.extend(scan_skills_directory(plugin_skills_dir))
  except Exception:
    pass
  return skills


class ChatbotSession(LLMMixin):
  _active_session = None

  def __init__(
    self,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    oracle_model: Optional[str] = None,
    context_size: Optional[int] = None,
    sandbox: Optional[str] = None,
    api_key: Optional[str] = None,
    url: Optional[str] = None,
    max_loops: int = 20,
    system_prompt_override: Optional[str] = None,
    prompt_mode: str = "replace",
    skills_paths: Optional[List[str]] = None,
    ondemand_skills_paths: Optional[List[str]] = None,
    max_read_chars: int = 40000,
    max_grep_results: int = 100,
    max_command_chars: int = 16000,
    max_history_tool_chars: int = 1000,
    history_keep_messages: int = 4,
    max_url_chars: int = 24000,
    max_dir_items: int = 200,
    static_skills: Optional[bool] = None,
    prompt_caching: bool = False,
    headless: bool = False,
    auto_approve: bool = False,
    autosave_interval: int = 60,
    god_mode: bool = False,
    whitelist: Optional[List[str]] = None,
    models: Optional[List[str]] = None,
    max_thinking_chars: int = 12000,
    max_thinking_leeway_chars: int = 2000,
    api_delay: float = 2.5,
    api_timeout: float = 90.0,
    oracle_timeout: float = 180.0,
    discovery_timeout: Optional[float] = None,
    profile: str = "coder",
    repo_map: Optional[bool] = None,
    repo_map_tokens: int = 1024,
    discovery_model: Optional[str] = None,
    discovery_loops: int = 50,
    roundtable_models: Optional[List[str]] = None,
    roundtable_moderator: Optional[str] = None,
    roundtable_timeout: float = 120.0,
    roundtable_max_tool_calls: int = 10,
    roundtable_refresh_interval: float = 2.5,
    backend: Optional[str] = None,
    docker_image: Optional[str] = None,
    docker_base_image: Optional[str] = None,
    dockerfile: Optional[str] = None,
    docker_build: bool = False,
    docker_host: Optional[str] = None,
    docker_network: Optional[str] = None,
    docker_reset: bool = False,
    docker_persistent: bool = True,
    docker_auth_proxy: bool = True,
    docker_auth_proxy_rw_urls: Optional[str] = None,
    bwrap_overlay: bool = True,
    bwrap_reset: bool = False,
    sandbox_specified: bool = False,
    mcp_config: Optional[str] = None,
    enable_mcp: bool = True,
    config: Optional[SessionConfig] = None
  ):
    ChatbotSession._active_session = self
    self.tool_calls_count: Dict[str, int] = {}
    self.external_binaries_count = 0
    self.external_binaries_breakdown: Dict[str, int] = {}
    
    if config is not None:
      self.config = config
    else:
      self.config = SessionConfig(
        provider=provider,
        model=model,
        oracle_model=oracle_model,
        context_size=context_size if context_size is not None else 8192,
        sandbox=sandbox if sandbox is not None else "./sandbox",
        api_key=api_key,
        url=url,
        max_loops=max_loops,
        system_prompt_override=system_prompt_override,
        prompt_mode=prompt_mode,
        skills_paths=skills_paths or [],
        ondemand_skills_paths=ondemand_skills_paths or [],
        max_read_chars=max_read_chars,
        max_grep_results=max_grep_results,
        max_command_chars=max_command_chars,
        max_history_tool_chars=max_history_tool_chars,
        history_keep_messages=history_keep_messages,
        max_url_chars=max_url_chars,
        max_dir_items=max_dir_items,
        static_skills=static_skills,
        prompt_caching=prompt_caching,
        headless=headless,
        auto_approve=auto_approve,
        autosave_interval=autosave_interval,
        god_mode=god_mode,
        whitelist=whitelist or [],
        models=models or ([model] if model else []),
        max_thinking_chars=max_thinking_chars,
        max_thinking_leeway_chars=max_thinking_leeway_chars,
        api_delay=api_delay,
        api_timeout=api_timeout,
        oracle_timeout=oracle_timeout,
        discovery_timeout=discovery_timeout,
        profile=profile,
        repo_map=repo_map,
        repo_map_tokens=repo_map_tokens,
        discovery_model=discovery_model,
        discovery_loops=discovery_loops,
        roundtable_models=roundtable_models or [],
        roundtable_moderator=roundtable_moderator,
        roundtable_timeout=roundtable_timeout,
        roundtable_max_tool_calls=roundtable_max_tool_calls,
        roundtable_refresh_interval=roundtable_refresh_interval,
        backend=backend or "auto",
        docker_image=docker_image,
        docker_base_image=docker_base_image,
        dockerfile=dockerfile,
        docker_build=docker_build,
        docker_host=docker_host,
        docker_network=docker_network,
        docker_reset=docker_reset,
        docker_persistent=docker_persistent,
        docker_auth_proxy=docker_auth_proxy,
        docker_auth_proxy_rw_urls=docker_auth_proxy_rw_urls,
        bwrap_overlay=bwrap_overlay,
        bwrap_reset=bwrap_reset,
        sandbox_specified=sandbox_specified,
        mcp_config=mcp_config,
        enable_mcp=enable_mcp
      )

    # In headless mode, auto-approve is implicitly True
    if self.config.headless:
      self.config.auto_approve = True

    # Ensure static_skills defaults correctly if not provided
    if self.config.static_skills is None:
      self.config.static_skills = (self.config.provider == "openrouter")

    # Ensure sandbox path is absolute
    self.config.sandbox = os.path.abspath(self.config.sandbox)

    # Ensure models list is never empty if we have an active model
    if not self.config.models and self.config.model:
      self.config.models = [self.config.model]

    self.background_commands = {}
    self.whitelisted_script_signatures = set()
    self.god_mode = getattr(self.config, "god_mode", False)
    self.next_task_id = 1
    self.max_completed_tasks = 10
    self._active_live = None
    self.staged_attachments: List[Any] = []
    
    if self.config.enable_mcp:
      from chatty.mcp import MCPManager
      self.mcp_manager = MCPManager(sandbox=self.config.sandbox, config_path=self.config.mcp_config)
      try:
        self.mcp_manager.load_and_connect()
      except Exception as e:
        logger.warning(f"Error initializing MCP servers: {e}")
    else:
      self.mcp_manager = None

    self.runner = SubprocessRunner(session=self)
    # Register weakref finalizer for automatic cleanup on garbage collection or program exit
    self._finalizer = weakref.finalize(self, cleanup_resources, self.background_commands, self.sandbox)
    
    # Internal state
    self._cached_history_tokens = None
    self.cumulative_prompt_tokens = 0
    self.cumulative_completion_tokens = 0
    self.token_to_char_ratio = 0.25
    self.model_usage = {}
    self._messages = CachedList([], on_change=self._invalidate_token_cache)
    self.current_loop = 0
    self.agent_profile = get_profile(getattr(self.config, "profile", "coder"))
    if self.config.repo_map is None:
      self.config.repo_map = self.agent_profile.enable_repo_map

    default_prompt = self.agent_profile.default_system_prompt

    if self.config.system_prompt_override:
      if self.config.prompt_mode == "integrate":
        self.system_prompt = default_prompt + "\n\n" + self.config.system_prompt_override
      else:
        self.system_prompt = self.config.system_prompt_override
    else:
      self.system_prompt = default_prompt

    # Load and append contents from .chatty/system_prompt/ directories if they exist
    dirs_to_check = []
    try:
      cur_dir = os.getcwd()
      cur_sys_prompt_dir = os.path.join(cur_dir, ".chatty", "system_prompt")
      if os.path.isdir(cur_sys_prompt_dir):
        dirs_to_check.append(os.path.abspath(cur_sys_prompt_dir))
    except Exception:
      pass

    try:
      sandbox_sys_prompt_dir = os.path.join(self.config.sandbox, ".chatty", "system_prompt")
      if os.path.isdir(sandbox_sys_prompt_dir):
        abs_sandbox_sys_prompt_dir = os.path.abspath(sandbox_sys_prompt_dir)
        if abs_sandbox_sys_prompt_dir not in dirs_to_check:
          dirs_to_check.append(abs_sandbox_sys_prompt_dir)
    except Exception:
      pass

    for prompt_dir in dirs_to_check:
      try:
        filenames = sorted(os.listdir(prompt_dir))
        for filename in filenames:
          file_path = os.path.join(prompt_dir, filename)
          if os.path.isfile(file_path):
            try:
              with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
                if content.strip():
                  self.system_prompt += "\n\n" + content.strip()
            except Exception as fe:
              logger.error(f"Error reading system prompt file {file_path}: {fe}")
      except Exception as e:
        logger.error(f"Error listing system prompt directory {prompt_dir}: {e}")

    self.multiline_mode = True
    self.explicit_skills = []
    self.client = None
    self.last_api_call_time = 0.0
    
    # Ensure sandbox exists
    os.makedirs(self.sandbox, exist_ok=True)
    os.chdir(self.sandbox)
    
    # Ensure .chatty/scratch exists and .gitignore ignores .chatty/
    self.scratch_dir = os.path.join(self.sandbox, ".chatty", "scratch")
    os.makedirs(self.scratch_dir, exist_ok=True)
    self._scratch_handled = False
    self.session_id = str(uuid.uuid4())[:8]
    self._auto_save_handled = False
    self._session_save_lock = threading.Lock()
    self._last_autosaved_signature = None
    self._autosave_stop_event = threading.Event()
    self._autosave_wakeup_event = threading.Event()
    self._autosave_thread: Optional[threading.Thread] = None
    from chatty.backup import ensure_gitignore_ignores_chatty
    ensure_gitignore_ignores_chatty(self.sandbox)
    
    # Initialize RepoMap
    self._repo_map = RepoMap(self.sandbox, max_tokens=self.config.repo_map_tokens)
    
    # Initialize client
    self.available_models = []
    self._models_loading = False
    self.init_client()
    self.update_available_models_async()
    
    # Landlock sandboxing support
    self.landlock_bin = None
    if sys.platform == "linux" and self.sandbox:
      try:
        from chatty.landlock import compile_landlock_binary
        self.landlock_bin = compile_landlock_binary()
      except Exception as e:
        logger.warning(f"Could not initialize Landlock support: {e}")
    
    # Initialize and register commands registry
    self._commands = COMMANDS
    
    # Whitelist and Interactive Permission Sets
    self.allowed_ro_paths: Set[str] = set()
    self.allowed_rw_paths: Set[str] = {os.path.realpath(tempfile.gettempdir())}
    self.temp_allowed_ro_paths: Set[str] = set()
    self.temp_allowed_rw_paths: Set[str] = set()
    
    # Process initial whitelist from arguments or config
    self.raw_whitelist = list(whitelist if whitelist is not None else (self.config.whitelist if hasattr(self.config, "whitelist") else []))
    for val in self.raw_whitelist:
      mode = "ro"
      path = val
      if ":" in val:
        if val.endswith(":ro"):
          mode = "ro"
          path = val[:-3]
        elif val.endswith(":rw"):
          mode = "rw"
          path = val[:-3]
      abs_path = os.path.realpath(path)
      if mode == "ro":
        self.allowed_ro_paths.add(abs_path)
        if not self.config.headless:
          console.print(f"[bold green]Added Whitelisted Read-Only path:[/bold green] {abs_path}")
      else:
        self.allowed_rw_paths.add(abs_path)
        if not self.config.headless:
          console.print(f"[bold green]Added Whitelisted Read-Write path:[/bold green] {abs_path}")
          
    self.backend = self._init_backend()
    if self.god_mode and not self.is_safe_backend():
      logger.warning("God-mode requested but backend is not sandboxed (must be docker, bwrap, or landlock). Disabling God-mode.")
      if not self.config.headless:
        console.print("[bold yellow]Warning: God-mode disabled because current backend is not a safe sandbox (docker, bwrap, or landlock).[/bold yellow]")
      self.god_mode = False
      if hasattr(self.config, "god_mode"):
        self.config.god_mode = False
    if getattr(self.config, "bwrap_reset", False) and hasattr(self.backend, "reset_sandbox"):
      self.backend.reset_sandbox()
      if not self.config.headless:
        console.print("[bold green]Bubblewrap sandbox writable mounts reset.[/bold green]")
    self._finalizer = weakref.finalize(self, cleanup_resources, self.background_commands, self.sandbox, self.backend)
    self.load_skills()
    self.start_autosave()
    logger.info(f"ChatbotSession initialized. Provider: {self.provider}, Model: {self.model}, Sandbox: {self.sandbox}, Backend: {self.backend.get_name()}")
    self._initialized = True

  def _init_backend(self):
    backend_mode = self.config.backend
    if backend_mode == "auto":
      from chatty.backends import is_docker_available
      docker_ok = is_docker_available(docker_host=self.config.docker_host)

      if self.config.dockerfile or self.config.docker_build or self.config.docker_host:
        backend_mode = "docker"
      elif docker_ok:
        backend_mode = "docker"
      elif sys.platform == "linux":
        from chatty.bwrap import is_bwrap_available
        if is_bwrap_available():
          backend_mode = "bwrap"
        elif self.landlock_bin:
          backend_mode = "landlock"
        else:
          if self.config.sandbox_specified:
            raise RuntimeError(
              "No sandboxing capabilities found (neither Docker, Bubblewrap, nor Linux Landlock is available), "
              "but a sandbox directory was specified. To allow commands to run directly on the host without sandboxing, "
              "specify --backend none."
            )
          backend_mode = "none"
      else:
        if self.config.sandbox_specified:
          raise RuntimeError(
            "No sandboxing capabilities found (neither Docker nor Linux Landlock is available), "
            "but a sandbox directory was specified. To allow commands to run directly on the host without sandboxing, "
            "specify --backend none."
          )
        backend_mode = "none"

    if backend_mode == "docker":
      from chatty.backends import DockerBackend
      ro_paths = list(self.allowed_ro_paths) + list(self.temp_allowed_ro_paths)
      rw_paths = list(self.allowed_rw_paths) + list(self.temp_allowed_rw_paths)

      # Docker containers have their own isolated /tmp; only mount host temp if explicitly whitelisted
      default_temp = os.path.realpath(tempfile.gettempdir())
      explicit_whitelist = {
        os.path.realpath(val[:-3] if val.endswith(":ro") or val.endswith(":rw") else val)
        for val in getattr(self, "raw_whitelist", [])
      }
      if default_temp not in explicit_whitelist:
        rw_paths = [p for p in rw_paths if p != default_temp]

      def _docker_status(msg: str) -> None:
        if not self.config.headless:
          console.print(f"[cyan]{msg}[/cyan]")

      backend = DockerBackend(
        session_id=self.session_id,
        host_sandbox=self.sandbox,
        image=self.config.docker_image,
        base_image=self.config.docker_base_image,
        dockerfile=self.config.dockerfile,
        build_image=self.config.docker_build,
        docker_host=self.config.docker_host,
        docker_network=self.config.docker_network,
        allowed_ro_paths=ro_paths,
        allowed_rw_paths=rw_paths,
        status_callback=_docker_status,
        persistent=self.config.docker_persistent,
        reset_container=self.config.docker_reset,
        enable_auth_proxy=self.config.docker_auth_proxy,
        rw_urls=self.config.docker_auth_proxy_rw_urls
      )
      backend.initialize()
      if not self.config.headless:
        console.print(f"[bold green]Docker Companion Container initialized:[/bold green] {backend.container_name} ({backend.image})")
      return backend
    elif backend_mode in ("bwrap", "bubblewrap"):
      from chatty.bwrap import is_bwrap_available
      if not is_bwrap_available():
        raise RuntimeError("Bubblewrap backend was requested, but bwrap is not available or cannot create namespaces on this system.")
      from chatty.backends import BubblewrapBackend
      enable_overlay = getattr(self.config, "bwrap_overlay", True)
      return BubblewrapBackend(
        sandbox=self.sandbox,
        allowed_ro_paths=lambda: list(self.allowed_ro_paths) + list(self.temp_allowed_ro_paths),
        allowed_rw_paths=lambda: list(self.allowed_rw_paths) + list(self.temp_allowed_rw_paths),
        enable_overlay=enable_overlay,
      )
    elif backend_mode == "landlock":
      if not self.landlock_bin:
        raise RuntimeError("Landlock backend was requested, but Landlock is not supported or failed to compile on this system.")
      from chatty.backends import LocalBackend
      return LocalBackend(
        sandbox=self.sandbox,
        landlock_bin=self.landlock_bin,
        allowed_rw_paths=lambda: list(self.allowed_rw_paths) + list(self.temp_allowed_rw_paths)
      )
    else:
      from chatty.backends import LocalBackend
      return LocalBackend(
        sandbox=self.sandbox,
        landlock_bin=None,
        allowed_rw_paths=lambda: []
      )

  @property
  def messages(self) -> List[Dict[str, Any]]:
    return self._messages

  @messages.setter
  def messages(self, value: List[Dict[str, Any]]):
    self._messages = CachedList(value, on_change=self._invalidate_token_cache)
    self._invalidate_token_cache()


  @contextlib.contextmanager
  def _pause_live(self):
    live = getattr(self, "_active_live", None)
    if live is not None:
      live.stop()
      try:
        yield
      finally:
        live.start()
    else:
      yield

  def _print(self, *args, **kwargs):
    if not self.headless:
      console.print(*args, **kwargs)

  def __getattr__(self, name: str) -> Any:
    if name == "config":
      raise AttributeError("config not initialized yet")
    config = self.__dict__.get("config")
    if config is not None and hasattr(config, name):
      return getattr(config, name)
    raise AttributeError(f"'{self.__class__.__name__}' object has no attribute '{name}'")

  def __setattr__(self, name: str, value: Any):
    config = self.__dict__.get("config")
    if name != "config" and config is not None and hasattr(config, name):
      setattr(config, name, value)
      if name == "autosave_interval":
        wakeup = self.__dict__.get("_autosave_wakeup_event")
        if wakeup is not None:
          wakeup.set()
      if name == "sandbox":
        try:
          abs_val = os.path.abspath(value)
          os.makedirs(abs_val, exist_ok=True)
          os.chdir(abs_val)
        except Exception as e:
          logger.error(f"Failed to change directory to new sandbox: {e}")
      elif name in ("model", "oracle_model", "discovery_model", "roundtable_models", "roundtable_moderator") and value:
        if self.__dict__.get("_initialized", False):
          if name == "model":
            task_name = "main"
          elif name == "oracle_model":
            task_name = "oracle"
          elif name == "discovery_model":
            task_name = "discovery"
          else:
            task_name = name
          sandbox_dir = getattr(self, "sandbox", None)
          save_model_for_task(task_name, value, sandbox=sandbox_dir)
      elif name in CONFIG_SPECS:
        if self.__dict__.get("_initialized", False):
          sandbox_dir = getattr(self, "sandbox", None)
          save_config_value(name, value, sandbox=sandbox_dir)
    else:
      super().__setattr__(name, value)

  @property
  def provider_instance(self) -> Any:
    from chatty.providers import get_provider
    return get_provider(self.provider)

  def load_skills(self):
    """Scans all configured skills directories and loads/merges valid skill definitions."""
    self.skills = {}
    self.ondemand_skills = {}
    
    workspace_root = find_workspace_root()
    roots = []
    
    # Hierarchical walk from CWD to repo root
    cwd = os.getcwd()
    curr = os.path.abspath(cwd)
    visited = set()
    while True:
      visited.add(curr)
      for folder in [".agents", ".agent", "_agents", "_agent", ".chatty"]:
        p = os.path.join(curr, folder)
        if os.path.exists(p) and os.path.isdir(p):
          roots.append(os.path.abspath(p))
      if os.path.exists(os.path.join(curr, ".git")):
        break
      parent = os.path.dirname(curr)
      if parent == curr or parent in visited:
        break
      curr = parent
      
    # Global Config Root
    home = os.path.expanduser("~")
    global_root = os.path.join(home, ".chatty", "config")
    if os.path.exists(global_root) and os.path.isdir(global_root):
      roots.append(os.path.abspath(global_root))
      
    # Deduplicate customization roots
    unique_roots = []
    for r in roots:
      if r not in unique_roots:
        unique_roots.append(r)
        
    all_skills = []
    
    # Load skills from Customization Roots (skills/ and plugins/ subdirs)
    for r in unique_roots:
      skills_dir = os.path.join(r, "skills")
      all_skills.extend(scan_skills_directory(skills_dir))
      
      plugins_dir = os.path.join(r, "plugins")
      all_skills.extend(scan_plugins_directory(plugins_dir))
      
      skills_json = os.path.join(r, "skills.json")
      if os.path.exists(skills_json):
        entries = parse_manifest_entries(skills_json, workspace_root)
        for entry in entries:
          all_skills.extend(scan_skills_directory(entry["path"], entry.get("include_only"), entry.get("exclude")))
          
      plugins_json = os.path.join(r, "plugins.json")
      if os.path.exists(plugins_json):
        entries = parse_manifest_entries(plugins_json, workspace_root)
        for entry in entries:
          plugin_skills_dir = os.path.join(entry["path"], "skills")
          all_skills.extend(scan_skills_directory(plugin_skills_dir, entry.get("include_only"), entry.get("exclude")))
          
    # Load from environment variables for backward compatibility
    env_paths = os.environ.get("CHATBOT_SKILLS_PATH", "")
    if env_paths:
      for p in env_paths.split(os.pathsep):
        p = p.strip()
        if p and os.path.exists(p) and os.path.isdir(p):
          all_skills.extend(scan_skills_directory(p))
          
    env_ondemand_paths = os.environ.get("CHATBOT_ONDEMAND_SKILLS_PATH", "")
    if env_ondemand_paths:
      for p in env_ondemand_paths.split(os.pathsep):
        p = p.strip()
        if p and os.path.exists(p) and os.path.isdir(p):
          all_skills.extend(scan_skills_directory(p))
          
    # Load from config parameters
    for p in getattr(self, "skills_paths", []):
      p = p.strip()
      if p and os.path.exists(p) and os.path.isdir(p):
        all_skills.extend(scan_skills_directory(p))
        
    for p in getattr(self, "ondemand_skills_paths", []):
      p = p.strip()
      if p and os.path.exists(p) and os.path.isdir(p):
        all_skills.extend(scan_skills_directory(p))
        
    # Sandbox directories
    sandbox_skills_dir = os.path.join(self.sandbox, "skills")
    if os.path.exists(sandbox_skills_dir) and os.path.isdir(sandbox_skills_dir):
      all_skills.extend(scan_skills_directory(sandbox_skills_dir))
      
    sandbox_ondemand_dir = os.path.join(self.sandbox, "ondemand_skills")
    if os.path.exists(sandbox_ondemand_dir) and os.path.isdir(sandbox_ondemand_dir):
      all_skills.extend(scan_skills_directory(sandbox_ondemand_dir))
      
    # Built-in skills shipped with the package
    script_dir = os.path.dirname(os.path.abspath(__file__))
    default_skills_dir = os.path.join(script_dir, "skills")
    if os.path.exists(default_skills_dir) and os.path.isdir(default_skills_dir):
      all_skills.extend(scan_skills_directory(default_skills_dir))
      
    # Populate the skills registry (preserves order, last discovered wins if names clash)
    for skill in all_skills:
      name = skill["metadata"].get("name")
      if name:
        self.skills[name] = skill
        self.ondemand_skills[name] = skill
        
    logger.info(f"Loaded {len(self.skills)} skills: {list(self.skills.keys())}")

  def get_active_system_prompt(self) -> str:
    """Returns system prompt integrated with dynamically activated skills."""
    if self.static_skills:
      active_skills = []
      # Append all static skills
      for skill_name, skill in sorted(self.skills.items()):
        meta = skill["metadata"]
        active_skills.append(f"### Skill: {meta.get('name')}\n{skill['body']}")
      # Append explicitly loaded on-demand skills
      for skill_name in sorted(self.explicit_skills):
        skill = self.ondemand_skills.get(skill_name)
        if skill:
          meta = skill["metadata"]
          active_skills.append(f"### Skill: {meta.get('name')}\n{skill['body']}")
      if not active_skills:
        prompt_text = self.system_prompt
      else:
        skills_text = "\n\n".join(active_skills)
        prompt_text = f"{self.system_prompt}\n\n## Available Skills\n{skills_text}"
      repo_map_str = self.get_repo_map()
      if repo_map_str:
        prompt_text += f"\n\n## Repository Map\nBelow is a structural map of key definitions across the workspace (ranked by centrality):\n```\n{repo_map_str}\n```"
      if hasattr(self, "backend") and self.backend:
        backend_addon = self.backend.get_system_prompt_addon()
        if backend_addon:
          prompt_text += f"\n\n{backend_addon}"
      return prompt_text

    # Progressive disclosure mode
    available_skills_lines = []
    sandbox_path = getattr(self, "sandbox", "")
    for skill_name, skill in sorted(self.skills.items()):
      meta = skill["metadata"]
      desc = meta.get("description") or "No description provided."
      desc = " ".join(desc.split())
      
      path_str = ""
      skill_path = skill.get("path")
      if skill_path:
        try:
          rel = os.path.relpath(skill_path, sandbox_path)
          if not rel.startswith(".."):
            path_str = f" (Location: {rel})"
          else:
            home = os.path.expanduser("~")
            if skill_path.startswith(home):
              path_str = f" (Location: ~{skill_path[len(home):]})"
            else:
              path_str = f" (Location: {skill_path})"
        except Exception:
          path_str = f" (Location: {skill_path})"
          
      available_skills_lines.append(f"- **{meta.get('name')}**: {desc}{path_str}")

    available_skills_text = ""
    if available_skills_lines:
      available_skills_text = "## Available Skills\n" + "\n".join(available_skills_lines)

    active_skills_blocks = []
    active_names = []
    for skill_name in sorted(self.explicit_skills):
      skill = self.skills.get(skill_name)
      if skill:
        meta = skill["metadata"]
        active_skills_blocks.append(f"### Skill: {meta.get('name')}\n{skill['body']}")
        active_names.append(meta.get("name"))

    activated_skills_text = ""
    if active_skills_blocks:
      logger.info(f"System prompt built with activated skills: {active_names}")
      activated_skills_text = "## Activated Skills\n" + "\n\n".join(active_skills_blocks)

    parts = [self.system_prompt]
    if available_skills_text:
      parts.append(available_skills_text)
    if activated_skills_text:
      parts.append(activated_skills_text)
    repo_map_str = self.get_repo_map()
    if repo_map_str:
      parts.append(f"## Repository Map\nBelow is a structural map of key definitions across the workspace (ranked by centrality):\n```\n{repo_map_str}\n```")
    if hasattr(self, "backend") and self.backend:
      backend_addon = self.backend.get_system_prompt_addon()
      if backend_addon:
        parts.append(backend_addon)

    return "\n\n".join(parts)

  def get_repo_map(self, refresh: bool = False) -> str:
    """Generates or retrieves the cached Tree-Sitter / PageRank repository map."""
    if not getattr(self.config, "repo_map", True):
      return ""
    if getattr(self, "_repo_map", None) is None or self._repo_map.sandbox_dir != os.path.abspath(self.sandbox):
      self._repo_map = RepoMap(self.sandbox, max_tokens=getattr(self.config, "repo_map_tokens", 1024))
    else:
      self._repo_map.max_tokens = getattr(self.config, "repo_map_tokens", 1024)
    if refresh:
      self._repo_map.cache.clear()
    return self._repo_map.generate_map()


  def update_available_models_async(self, force_refresh=False):
    import threading
    if self._models_loading:
      return
    self._models_loading = True
    
    def fetch_thread():
      try:
        models = fetch_available_models(self, force_refresh=force_refresh)
        self.available_models = models
      except Exception as e:
        logger.error(f"Background models fetch error: {e}")
      finally:
        self._models_loading = False
        
    threading.Thread(target=fetch_thread, daemon=True).start()


  def get_discovery_model(self) -> str:
    """Returns the configured discovery model, or provider default scout model."""
    if getattr(self.config, "discovery_model", None):
      return self.config.discovery_model
    try:
      default_scout = self.provider_instance.get_default_discovery_model(
        self.api_key,
        profile=getattr(self.agent_profile, "name", "coder")
      )
      if default_scout:
        return default_scout
    except Exception as e:
      logger.debug(f"Error resolving provider default discovery model: {e}")
    return self.model

  def run_discovery(self, task: str, max_loops: Optional[int] = None) -> str:
    """Runs codebase reconnaissance using the discovery agent."""
    from chatty.discovery import run_discovery
    return run_discovery(self, task, max_loops=max_loops)

  def run_web_research(self, query: str, max_loops: Optional[int] = None) -> str:
    """Runs web research using the scout agent."""
    from chatty.discovery import run_web_research
    return run_web_research(self, query, max_loops=max_loops)

  def get_roundtable_models(self) -> List[str]:
    """Returns configured roundtable models list, or saved from .chatty, or fallback to active model."""
    configured = getattr(self.config, "roundtable_models", None)
    if configured:
      return list(configured)
    saved = get_saved_models(getattr(self, "sandbox", None))
    saved_models = saved.get("roundtable_models")
    if saved_models:
      return list(saved_models)
    return [self.model] if self.model else []

  def get_roundtable_moderator(self) -> Optional[str]:
    """Returns configured roundtable moderator, or saved from .chatty, or active model."""
    configured = getattr(self.config, "roundtable_moderator", None)
    if configured:
      return configured
    saved = get_saved_models(getattr(self, "sandbox", None))
    return saved.get("roundtable_moderator") or self.model

  def run_roundtable(
    self,
    query: str,
    models: Optional[List[str]] = None,
    moderator: Optional[str] = None,
    max_rounds: int = 3,
    relevant_files: Optional[List[str]] = None,
    context: Optional[str] = None
  ) -> str:
    """Runs a multi-model consensus deliberation."""
    from chatty.roundtable import run_roundtable
    return run_roundtable(
      self,
      query,
      models=models,
      moderator=moderator,
      max_rounds=max_rounds,
      relevant_files=relevant_files,
      context=context
    )

  def tool_run_tests(self, command: str = None) -> str:
    """Run tests in the sandbox, auto-detecting the testing framework if no command is provided."""
    return self.runner.tool_run_tests(command)

  def validate_command_safety(self, command: str) -> Optional[str]:
    """Validates that the shell command does not bypass dedicated tools."""
    return validate_command_safety(command, session=self)

  def tool_run_command(self, command: str, output_filter: Optional[str] = None, tail_lines: Optional[int] = None, head_lines: Optional[int] = None, combine_stderr: bool = False) -> str:
    """Execute a shell command, transitioning to background execution if it takes too long."""
    return self.runner.tool_run_command(command, output_filter, tail_lines, head_lines, combine_stderr)

  def tool_check_background_command(
    self,
    task_id: str,
    timeout: Optional[float] = None,
    output_filter: Optional[str] = None,
    tail_lines: Optional[int] = None,
    head_lines: Optional[int] = None,
  ) -> str:
    """Check status of a background task and read its currently accumulated stdout and stderr."""
    return self.runner.tool_check_background_command(task_id, timeout, output_filter, tail_lines, head_lines)

  def tool_peek_task_output(
    self,
    task_id: str,
    tail_lines: Optional[int] = 20,
    output_filter: Optional[str] = None,
    head_lines: Optional[int] = None
  ) -> str:
    """Peek at the currently accumulated output of a background task without blocking."""
    return self.runner.tool_peek_task_output(task_id, tail_lines, output_filter, head_lines)

  def tool_kill_process(self, task_id: str) -> str:
    """Terminate a background task/process by its Task ID."""
    return self.runner.tool_kill_process(task_id)

  def cleanup_background_commands(self):
    """Kills all active background tasks and removes temporary files."""
    self.runner.cleanup_background_commands()

  def cleanup_scratch(self, prompt: bool = True):
    """Wipes the .chatty/scratch directory, prompting the user if interactive."""
    if getattr(self, "_scratch_handled", False):
      return
    self._scratch_handled = True
    scratch_dir = getattr(self, "scratch_dir", None)
    if not scratch_dir:
      scratch_dir = os.path.join(self.sandbox, ".chatty", "scratch")
    if not os.path.exists(scratch_dir):
      return
    try:
      items = [f for f in os.listdir(scratch_dir) if f != ".gitkeep"]
    except OSError:
      return
    if not items:
      return
    wipe = True
    if prompt and not self.headless:
      try:
        rel_dir = os.path.relpath(scratch_dir, self.sandbox)
        with self._pause_live():
          self._print(f"\nWipe temporary scratch directory ({rel_dir})? [bold green]\\[Y/n][/bold green] ", end="")
          resp = input().strip().lower()
          if resp in ("n", "no"):
            wipe = False
      except (KeyboardInterrupt, EOFError):
        pass
    if wipe:
      try:
        for item in items:
          item_path = os.path.join(scratch_dir, item)
          if os.path.isdir(item_path):
            shutil.rmtree(item_path)
          else:
            os.unlink(item_path)
        if not self.headless and prompt:
          self._print("[bold green]Scratch directory wiped.[/bold green]")
        logger.info("Scratch directory wiped successfully.")
      except Exception as e:
        logger.warning(f"Failed to wipe scratch directory: {e}")

  def _prune_background_commands(self):
    """Prunes old completed background commands."""
    return self.runner._prune_background_commands()

  def _get_pgroup_resources(self, pid: Any) -> Optional[Dict[str, Any]]:
    """Get process group resource usage."""
    return self.runner._get_pgroup_resources(pid)

  def _format_pgroup_resources(self, pid: Any) -> str:
    """Format the process group resources as a user-friendly string."""
    return self.runner._format_pgroup_resources(pid)

  def _apply_output_filters(self, text: str, output_filter: Optional[str] = None, head_lines: Optional[int] = None, tail_lines: Optional[int] = None) -> str:
    """Applies output filter regex, head/tail limits, and joins lines."""
    return self.runner._apply_output_filters(text, output_filter, head_lines, tail_lines)


  def extract_tool_calls_from_text(self, text: str) -> List[Dict[str, Any]]:
    """Attempts to parse JSON tool calls from plain text content when the LLM returns

    JSON tool calls as a plain text string instead of using structured
    tool_calls fields.
    """
    text = text.strip()

    def parse_single_dict_tool_call(data: Any) -> Optional[Dict[str, Any]]:
      if not isinstance(data, dict):
        return None
      if "name" in data and "arguments" in data:
        args = data["arguments"]
        if isinstance(args, str):
          try:
            json.loads(args)
            args_str = args
          except Exception:
            args_str = json.dumps(args)
        else:
          args_str = json.dumps(args)
        return {
          "id": "call_text_parsed",
          "type": "function",
          "function": {
            "name": data["name"],
            "arguments": args_str
          }
        }
      elif data.get("type") == "function" and "function" in data:
        func = data["function"]
        if isinstance(func, dict) and "name" in func and "arguments" in func:
          args = func["arguments"]
          if isinstance(args, str):
            try:
              json.loads(args)
              args_str = args
            except Exception:
              args_str = json.dumps(args)
          else:
            args_str = json.dumps(args)
          return {
            "id": "call_text_parsed",
            "type": "function",
            "function": {
              "name": func["name"],
              "arguments": args_str
            }
          }
      return None

    # 1. Check if the entire text is a JSON object
    try:
      data = json.loads(text, strict=False)
      tool_call = parse_single_dict_tool_call(data)
      if tool_call:
        return [tool_call]
    except Exception:
      try:
        data = json.loads(repair_json(text), strict=False)
        tool_call = parse_single_dict_tool_call(data)
        if tool_call:
          return [tool_call]
      except Exception:
        pass

    # 2. Try parsing code blocks
    import re
    code_blocks = re.findall(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
    for block in code_blocks:
      try:
        data = json.loads(block.strip(), strict=False)
        tool_call = parse_single_dict_tool_call(data)
        if tool_call:
          return [tool_call]
      except Exception:
        try:
          data = json.loads(repair_json(block.strip()), strict=False)
          tool_call = parse_single_dict_tool_call(data)
          if tool_call:
            return [tool_call]
        except Exception:
          pass

    # 3. Try parsing nested braces using brace tracking
    n = len(text)
    for i in range(n):
      if text[i] == '{':
        brace_count = 0
        in_string = False
        escaped = False
        for j in range(i, n):
          char = text[j]
          if in_string:
            if escaped:
              escaped = False
            elif char == '\\':
              escaped = True
            elif char == '"':
              in_string = False
          else:
            if char == '"':
              in_string = True
            elif char == '{':
              brace_count += 1
            elif char == '}':
              brace_count -= 1
              if brace_count == 0:
                potential = text[i:j+1]
                try:
                  data = json.loads(potential, strict=False)
                  tool_call = parse_single_dict_tool_call(data)
                  if tool_call:
                    return [tool_call]
                except Exception:
                  try:
                    data = json.loads(repair_json(potential), strict=False)
                    tool_call = parse_single_dict_tool_call(data)
                    if tool_call:
                      return [tool_call]
                  except Exception:
                    pass
                break

    return []


  def get_tools(self) -> Optional[List[Dict[str, Any]]]:
    """Returns list of tools, optionally annotated with cache_control for OpenRouter."""
    if not TOOLS_SCHEMA:
      return None

    from chatty.tools import get_available_formatters
    available = get_available_formatters()
    available_str = ", ".join(available) if available else "none detected"

    has_oracle = bool(self.get_oracle_model())
    profile = getattr(self, "agent_profile", None) or get_profile(getattr(self.config, "profile", "coder"))
    excluded = profile.excluded_tools if profile else set()

    tools = []
    for t in TOOLS_SCHEMA:
      t_copy = dict(t)
      t_name = t_copy["function"]["name"]
      if t_name in excluded:
        continue
      if t_name == "ask_oracle" and not has_oracle:
        continue
      if t_name == "search_web":
        # Hide raw search_web from the main LLM so it delegates to web_research instead
        continue
      if t_name == "format_file":
        t_copy["function"] = dict(t_copy["function"])
        t_copy["function"]["description"] = (
          "Format source code files using the appropriate formatter. Shows a diff of changes. "
          f"Detected available formatters on this system: {available_str}. "
          "Automatically detects repo configurations like .style.yapf, .clang-format, pyproject.toml, or .prettierrc, "
          "or you can specify a custom formatter and the path to a tool-specific rules/configuration file. "
          "Supports single files, directories, glob patterns (e.g. 'src/**/*.py'), or multiple paths."
        )
      tools.append(t_copy)

    if hasattr(self, "mcp_manager") and self.mcp_manager:
      try:
        mcp_tools = self.mcp_manager.get_tools_schema()
        tools.extend(mcp_tools)
      except Exception as e:
        logger.warning(f"Error fetching MCP tools: {e}")

    if self.prompt_caching:
      if tools:
        tools[-1] = dict(tools[-1])
        tools[-1]["cache_control"] = {"type": "ephemeral"}
      return tools
    return tools


  def add_user_message(self, user_input: str) -> Dict[str, Any]:
    """
    Constructs and appends the user message, incorporating any staged attachments
    and inline @path file references into a multimodal payload, then clears staged_attachments.
    """
    from chatty.attachments import format_multimodal_user_message, process_inline_attachments

    inline_attachments, inline_warnings = process_inline_attachments(
      user_input, getattr(self, "sandbox", None)
    )
    if inline_warnings:
      console_print = self._print if hasattr(self, "_print") else print
      for warn in inline_warnings:
        console_print(f"[yellow]Attachment notice:[/yellow] {warn}")

    staged = list(getattr(self, "staged_attachments", []))
    staged_original_paths = {att.original_path for att in staged}

    for att in inline_attachments:
      if att.original_path not in staged_original_paths:
        staged.append(att)
        staged_original_paths.add(att.original_path)

    if staged:
      msg = format_multimodal_user_message(user_input, staged)
      if hasattr(self, "staged_attachments") and self.staged_attachments:
        self.staged_attachments.clear()
    else:
      msg = {"role": "user", "content": user_input}

    self.messages.append(msg)
    return msg


  def handle_command(self, cmd_line: str) -> bool:
    """
    Parses and handles slash commands.
    Returns True if program should continue, False to exit.
    """
    parts = cmd_line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1] if len(parts) > 1 else ""
    
    handler = self._commands.get(cmd)
    if handler:
      return handler(self, arg)
    
    console_print = self._print if hasattr(self, "_print") else console.print
    console_print(f"[bold red]Unknown command:[/bold red] {cmd}. Type [cyan]/help[/cyan] for options.")
    return True

  def compress_context(self, keep_messages: Optional[int] = None):
    """Summarizes the history, clears the context, and reloads the summary."""
    if not self.messages:
      self._print("[bold yellow]History is empty. Nothing to compress.[/bold yellow]")
      return

    if keep_messages is None:
      keep_messages = self.history_keep_messages

    keep_messages = min(keep_messages, len(self.messages))
    keep_msgs = self.messages[-keep_messages:] if keep_messages > 0 else []

    # Prepare messages for summarization
    active_messages = self.prune_history()
    summary_instruction = (
      "Summarize our progress and active context. You MUST structure your response exactly as follows:\n\n"
      "### 📋 Goal & Task Context\n"
      "<Describe the current high-level goal and active subtasks>\n\n"
      "### 🛠️ Codebase Modifications & Environment State\n"
      "<List files created/modified, active paths/permissions, and critical variables>\n\n"
      "### ⚠️ Immediate Issues or Failures\n"
      "<List recent failing tests, compilation errors, or blockages>\n\n"
      "### ⏭️ Next Steps\n"
      "<List 1-3 immediate action items>\n\n"
      "Keep the summary concise but preserve all technical details, filenames, "
      "function names, paths, and key design decisions."
    )

    # Check for previous summaries in active messages
    has_prev_summary = any(
      "Summarize our progress and task context" in (msg.get("content") or "")
      for msg in active_messages
    )
    if has_prev_summary:
      summary_instruction += (
        "\n\nIMPORTANT: A previous summary is present in the history. You must carry "
        "forward all unresolved goals, code modifications, background context, and system "
        "state from it into the new summary."
      )

    if active_messages and active_messages[-1].get("role") == "user":
      last_msg = active_messages[-1]
      if last_msg.get("content"):
        last_msg["content"] = f"{last_msg['content']}\n\n{summary_instruction}"
      else:
        last_msg["content"] = summary_instruction
    else:
      active_messages.append({"role": "user", "content": summary_instruction})

    # Log request details in DEBUG mode
    self._log_llm_request(active_messages, None)

    content_accumulated = ""
    logger.info("Generating summary for /compress command")
    max_retries = 3
    for attempt in range(1, max_retries + 1):
      try:
        panels = [{"title": "Context Compression", "content": "Connecting to LLM for summary...", "border_style": "yellow"}]
        with optional_live(LiveScreenLayout(panels, self.get_rich_status_bar()),
                           console=console, enabled=not self.headless, refresh_per_second=12) as live:
          
          # Resolve model and provider
          actual_model, extra_kwargs, extra_body = self._resolve_model_spec(self.model)
          
          self._throttle_request()
          kwargs = {
            "model": actual_model,
            "messages": active_messages,
            "stream": True
          }
          if extra_kwargs:
            kwargs.update(extra_kwargs)
          if extra_body:
            kwargs["extra_body"] = extra_body

          stream = None
          if self.supports_stream_options(actual_model):
            try:
              stream_kwargs = dict(kwargs)
              stream_kwargs["stream_options"] = {"include_usage": True}
              stream = self._create_completion(**stream_kwargs)
            except Exception as e:
              if self._is_retryable_exception(e):
                raise
              logger.debug(f"Failed to call API with stream_options: {e}. Retrying without stream_options.")
              self.mark_stream_options_unsupported(actual_model)
              self._throttle_request()

          if stream is None:
            stream = self._create_completion(**kwargs)
          
          extra_fields_accumulated = {
            "reasoning": "",
            "reasoning_content": "",
            "reasoning_details": None,
            "thought_signature": None
          }
          last_extra_fields = {
            "reasoning": None,
            "reasoning_content": None,
            "reasoning_details": None,
            "thought_signature": None
          }
          first_metadata_chunk = True
          usage_metadata = None
          chunk_id = None
          resp_model = None
          sys_fp = None
          finish_reason = None
          for chunk in stream:
            # Capture usage if present
            if hasattr(chunk, "usage") and chunk.usage:
              usage_metadata = chunk.usage
            elif hasattr(chunk, "model_extra") and chunk.model_extra and "usage" in chunk.model_extra:
              usage_metadata = chunk.model_extra["usage"]

            # Log metadata on first chunk
            if first_metadata_chunk:
              chunk_id = getattr(chunk, "id", None)
              resp_model = getattr(chunk, "model", None)
              sys_fp = getattr(chunk, "system_fingerprint", None)
              logger.debug(
                f"LLM context compression response started. Chunk ID: {chunk_id}, Model: {resp_model}, System Fingerprint: {sys_fp}"
              )
              first_metadata_chunk = False

            if not chunk.choices:
              continue
            choice = chunk.choices[0]
            delta = choice.delta
            if hasattr(choice, "finish_reason") and choice.finish_reason:
              finish_reason = choice.finish_reason
            
            # Extract any OpenRouter extra fields for reasoning/thought
            extra_fields = ["reasoning", "reasoning_content", "reasoning_details", "thought_signature"]
            has_new_reasoning = False
            for field in extra_fields:
              val = getattr(delta, field, None)
              if val is None and hasattr(delta, "model_extra") and delta.model_extra:
                val = delta.model_extra.get(field)
              if val is None and isinstance(delta, dict):
                val = delta.get(field)
                
              if val is not None:
                has_new_reasoning = True
                if field in ("reasoning", "reasoning_content"):
                  if isinstance(val, str) and isinstance(extra_fields_accumulated[field], str):
                    if val.startswith(extra_fields_accumulated[field]):
                      extra_fields_accumulated[field] = val
                    else:
                      is_duplicate = (val == last_extra_fields[field])
                      is_metadata_like = len(val) > 1 or any(ord(c) > 0x2000 for c in val)
                      if not (is_duplicate and is_metadata_like):
                        extra_fields_accumulated[field] += val
                  else:
                    extra_fields_accumulated[field] = val
                else:
                  extra_fields_accumulated[field] = val
                  
                last_extra_fields[field] = val

            if delta.content:
              content_accumulated += delta.content

            reasoning_accumulated = (extra_fields_accumulated.get("reasoning_content") or 
                                     extra_fields_accumulated.get("reasoning") or "")

            if delta.content or has_new_reasoning:
              display_panels = []
              if reasoning_accumulated.strip():
                display_panels.append({
                  "title": "Thinking",
                  "content": reasoning_accumulated,
                  "border_style": "yellow"
                })
              if content_accumulated:
                display_panels.append({
                  "title": "Context Summary",
                  "content": content_accumulated,
                  "border_style": "yellow"
                })
              if display_panels:
                live.update(LiveScreenLayout(display_panels, self.get_rich_status_bar()))
          
          # Remove status bar before exiting Live context
          display_panels = []
          if reasoning_accumulated.strip():
            display_panels.append({
              "title": "Thinking",
              "content": reasoning_accumulated,
              "border_style": "yellow"
            })
          if content_accumulated:
            display_panels.append({
              "title": "Context Summary",
              "content": content_accumulated,
              "border_style": "yellow"
            })
          live.update(LiveScreenLayout(display_panels, None))
              
        logger.info("Summary generation succeeded")
        self._log_llm_response_summary(
          content_accumulated=content_accumulated,
          tool_calls_accumulated=[],
          extra_fields_accumulated=extra_fields_accumulated,
          finish_reason=finish_reason,
          usage=usage_metadata,
          response_model=resp_model,
          system_fingerprint=sys_fp,
          chunk_id=chunk_id
        )
        self.last_api_call_time = time.time()
        break
      except Exception as e:
        self.last_api_call_time = time.time()
        logger.exception("Error calling LLM API for context summary")
        formatted_err = self._format_api_error(e)
        if attempt < max_retries and self._is_retryable_exception(e):
          err_msg = str(e).lower()
          is_rate_limit = any(ind in err_msg for ind in [
            "rate limit", "rate-limit", "rate_limited", "rate-limited",
            "too many requests", "high-frequency", "risk_control", "risk control"
          ])
          backoff_time = 5 * (2 ** attempt) if is_rate_limit else 2 ** attempt
          self._print(f"[bold yellow]⚠️  Error calling API for summary: {formatted_err}. Retrying in {backoff_time}s (attempt {attempt}/{max_retries})...[/bold yellow]")
          time.sleep(backoff_time)
          content_accumulated = ""
          continue
        else:
          self._print(f"[bold red]Error calling API for summary:[/bold red] {formatted_err}")
          return

    if not content_accumulated.strip():
      self._print("[bold red]Failed to generate summary. Context was not cleared.[/bold red]")
      return

    # Clear and reload context
    self.messages.clear()
    self.messages.append({
      "role": "user",
      "content": "Summarize our progress and task context so far to optimize the context window."
    })
    self.messages.append({
      "role": "assistant",
      "content": content_accumulated
    })
    if keep_msgs:
      self.messages.extend(keep_msgs)
    
    self._print("[bold green]Conversation history cleared and recap reloaded.[/bold green]")

  def save_session(self, file_path: str, session_id_override: Optional[str] = None):
    """Saves session state to a JSON file atomically."""
    file_path = os.path.expanduser(file_path)
    if not os.path.isabs(file_path):
      file_path = os.path.join(self.sandbox, file_path)
    dir_name = os.path.dirname(file_path)
    if dir_name:
      os.makedirs(dir_name, exist_ok=True)
    save_lock = getattr(self, "_session_save_lock", None)
    lock_ctx = save_lock if save_lock is not None else contextlib.nullcontext()
    with lock_ctx:
      session_data = {
        "session_id": session_id_override or getattr(self, "session_id", None),
        "timestamp": time.time(),
        "provider": self.provider,
        "model": self.model,
        "models": list(self.models),
        "oracle_model": getattr(self, "oracle_model", None),
        "discovery_model": getattr(self, "discovery_model", None),
        "discovery_loops": getattr(self, "discovery_loops", 50),
        "roundtable_models": list(getattr(self, "roundtable_models", [])),
        "roundtable_moderator": getattr(self, "roundtable_moderator", None),
        "context_size": self.context_size,
        "sandbox": self.sandbox,
        "max_loops": self.max_loops,
        "system_prompt": self.system_prompt,
        "explicit_skills": list(self.explicit_skills),
        "messages": list(self.messages),
        "tool_calls_count": dict(self.tool_calls_count),
        "external_binaries_count": self.external_binaries_count,
        "external_binaries_breakdown": dict(self.external_binaries_breakdown),
        "cumulative_prompt_tokens": getattr(self, "cumulative_prompt_tokens", 0),
        "cumulative_completion_tokens": getattr(self, "cumulative_completion_tokens", 0),
        "token_to_char_ratio": getattr(self, "token_to_char_ratio", 0.25),
        "model_usage": dict(getattr(self, "model_usage", {})),
      }
      if self.api_key:
        session_data["api_key"] = self.api_key
      if self.url:
        session_data["url"] = self.url
      payload = json.dumps(session_data, indent=2, default=str)
    fd, tmp_path = tempfile.mkstemp(dir=dir_name or ".", prefix=".tmp_session_", suffix=".json")
    try:
      with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
      os.replace(tmp_path, file_path)
    except Exception:
      try:
        if os.path.exists(tmp_path):
          os.remove(tmp_path)
      except OSError:
        pass
      raise

  def load_session(self, file_path: str):
    """Loads session state from a JSON file."""
    from chatty.session_cache import find_cached_session
    resolved_path = find_cached_session(self.sandbox, file_path)
    if resolved_path:
      file_path = resolved_path
    else:
      file_path = os.path.expanduser(file_path)
      if not os.path.isabs(file_path):
        file_path = os.path.join(self.sandbox, file_path)
    with open(file_path, "r", encoding="utf-8") as f:
      session_data = json.load(f)
    if "session_id" in session_data and session_data["session_id"] and session_data["session_id"] != "last-session":
      self.session_id = session_data["session_id"]
    if "provider" in session_data:
      self.provider = session_data["provider"]
    if "model" in session_data:
      self.model = session_data["model"]
    if "models" in session_data:
      self.models = session_data["models"]
    if "oracle_model" in session_data:
      self.oracle_model = session_data["oracle_model"]
    if "discovery_model" in session_data:
      self.discovery_model = session_data["discovery_model"]
    if "discovery_loops" in session_data:
      self.discovery_loops = session_data["discovery_loops"]
    if "roundtable_models" in session_data:
      self.roundtable_models = session_data["roundtable_models"]
    if "roundtable_moderator" in session_data:
      self.roundtable_moderator = session_data["roundtable_moderator"]
    if "context_size" in session_data:
      self.context_size = session_data["context_size"]
    if "sandbox" in session_data:
      sandbox_path = os.path.abspath(session_data["sandbox"])
      if os.path.exists(sandbox_path):
        self.sandbox = sandbox_path
    if "max_loops" in session_data:
      self.max_loops = session_data["max_loops"]
    if "system_prompt" in session_data:
      self.system_prompt = session_data["system_prompt"]
    if "explicit_skills" in session_data:
      self.explicit_skills = session_data["explicit_skills"]
    if "messages" in session_data:
      self.messages = session_data["messages"]
    if "tool_calls_count" in session_data:
      self.tool_calls_count = session_data["tool_calls_count"]
    if "external_binaries_count" in session_data:
      self.external_binaries_count = session_data["external_binaries_count"]
    if "external_binaries_breakdown" in session_data:
      self.external_binaries_breakdown = session_data["external_binaries_breakdown"]
    if "api_key" in session_data:
      self.api_key = session_data["api_key"]
    if "url" in session_data:
      self.url = session_data["url"]
    self.cumulative_prompt_tokens = session_data.get("cumulative_prompt_tokens", 0)
    self.cumulative_completion_tokens = session_data.get("cumulative_completion_tokens", 0)
    self.token_to_char_ratio = session_data.get("token_to_char_ratio", 0.25)
    self.model_usage = session_data.get("model_usage", {})
    if not self.model_usage and (self.cumulative_prompt_tokens > 0 or self.cumulative_completion_tokens > 0):
      self.model_usage = {
        self.model: {
          "prompt_tokens": self.cumulative_prompt_tokens,
          "completion_tokens": self.cumulative_completion_tokens
        }
      }
    self.init_client()
    self.load_skills()

  def add_whitelist_path(self, path: str, mode: str = "rw") -> str:
    """Adds a path to the whitelist for read-only or read-write access."""
    abs_path = os.path.realpath(path)
    if mode == "ro":
      self.allowed_ro_paths.add(abs_path)
    else:
      self.allowed_rw_paths.add(abs_path)
    return abs_path

  def remove_whitelist_path(self, path: str) -> Tuple[str, bool]:
    """Removes a path from the whitelist."""
    abs_path = os.path.realpath(path)
    removed = False
    if abs_path in self.allowed_ro_paths:
      self.allowed_ro_paths.remove(abs_path)
      removed = True
    if abs_path in self.allowed_rw_paths:
      self.allowed_rw_paths.remove(abs_path)
      removed = True
    return abs_path, removed

  def clear_whitelist_paths(self):
    """Clears all whitelisted paths."""
    self.allowed_ro_paths.clear()
    self.allowed_rw_paths.clear()

  def has_path_permission(self, path: str, write: bool = False) -> bool:
    """Checks if an absolute path is whitelisted for the given access mode."""
    abs_path = os.path.realpath(path)
    
    # A path whitelisted for RW implicitly has RO access as well
    for allowed in self.allowed_rw_paths:
      if os.path.commonpath([allowed, abs_path]) == allowed:
        return True
    for allowed in self.temp_allowed_rw_paths:
      if os.path.commonpath([allowed, abs_path]) == allowed:
        return True
        
    # Check RO whitelist only if we don't need write access
    if not write:
      for allowed in self.allowed_ro_paths:
        if os.path.commonpath([allowed, abs_path]) == allowed:
          return True
      for allowed in self.temp_allowed_ro_paths:
        if os.path.commonpath([allowed, abs_path]) == allowed:
          return True
          
    return False

  def prompt_for_path_permission(self, target_path: str, write: bool = False) -> bool:
    """Prompts the user to allow/deny access to a path, specifying RO/RW mode."""
    if self.headless:
      return False

    abs_path = os.path.realpath(target_path)
    mode_str = "READ-WRITE" if write else "READ-ONLY"
    
    self._print(f"\n[bold yellow]⚠️  Warning: AI is attempting {mode_str} access to a path outside the sandbox:[/bold yellow]")
    self._print(f"   Target path: [cyan]{abs_path}[/cyan]\n")
    
    try:
      with self._pause_live():
        self._print(
          f"Allow {mode_str} access? "
          f"[bold green]\\[y][/bold green]es / "
          f"[bold red]\\[n][/bold red]o / "
          f"[bold cyan]\\[a][/bold cyan]lways (whitelist file) / "
          f"[bold magenta]\\[p][/bold magenta]arents (whitelist upper folder): ",
          end=""
        )
        response = input().strip().lower()
        
        if response == 'a':
          if write:
            self.allowed_rw_paths.add(abs_path)
          else:
            self.allowed_ro_paths.add(abs_path)
          logger.info(f"User whitelisted {mode_str} access to: {abs_path}")
          return True
          
        elif response == 'p':
          # Compile parent directories up to the root
          parents = []
          curr = os.path.dirname(abs_path)
          while True:
            parents.append(curr)
            next_curr = os.path.dirname(curr)
            if next_curr == curr:
              break
            curr = next_curr
            
          # Limit display to the top 5 closest parent directories to keep terminal clean
          parents = parents[:5]
          
          self._print("\n[bold cyan]Select an upper directory to whitelist recursively:[/bold cyan]")
          for idx, parent in enumerate(parents, 1):
            self._print(f"  {idx}: {parent}")
          self._print("  c: Cancel\n")
          
          self._print("Enter choice (1-N or c): ", end="")
          choice = input().strip().lower()
          if choice == 'c':
            return False
          try:
            choice_idx = int(choice) - 1
            if 0 <= choice_idx < len(parents):
              chosen_parent = parents[choice_idx]
              if write:
                self.allowed_rw_paths.add(chosen_parent)
              else:
                self.allowed_ro_paths.add(chosen_parent)
              logger.info(f"User whitelisted parent path {mode_str} access to: {chosen_parent}")
              return True
            else:
              self._print("[bold red]Invalid selection.[/bold red]")
              return False
          except ValueError:
            self._print("[bold red]Invalid selection.[/bold red]")
            return False
            
        elif response in ('y', 'yes'):
          if write:
            self.temp_allowed_rw_paths.add(abs_path)
          else:
            self.temp_allowed_ro_paths.add(abs_path)
          logger.info(f"User allowed {mode_str} access once to: {abs_path}")
          return True
        else:
          logger.info(f"User denied access to: {abs_path}")
          return False
    except (KeyboardInterrupt, EOFError):
      return False

  def is_safe_backend(self) -> bool:
    """Checks if the active execution backend is a safe sandbox (docker, bwrap, or landlock)."""
    if hasattr(self, "backend") and self.backend is not None:
      if hasattr(self.backend, "is_sandboxed"):
        return bool(self.backend.is_sandboxed())
      return self.backend.get_name() in ("docker", "bwrap", "landlock")
    return False

  def prompt_for_script_permission(self, code_str: str, signature: str) -> bool:
    """Prompts the user to allow/deny execution of a Python script with an option to whitelist its signature."""
    if self.headless:
      return False

    self._print("\n[bold yellow]================================================================================[/bold yellow]")
    self._print("[bold yellow]⚠️  The LLM is trying to execute a Python script that accesses the filesystem.[/bold yellow]")
    self._print("[bold yellow]================================================================================[/bold yellow]\n")

    # Render syntax highlighted script
    from rich.syntax import Syntax
    syntax = Syntax(code_str, "python", theme="monokai", line_numbers=True)
    self._print(Panel(syntax, title="[cyan]Python Code[/cyan]"))

    self._print("\n[bold cyan]Signature (Operations):[/bold cyan]")
    if signature:
      for op in signature.split(','):
        self._print(f"  - [yellow]{op}[/yellow]")
    else:
      self._print("  - [yellow](No forbidden filesystem operations detected in AST)[/yellow]")
    self._print("")

    try:
      with self._pause_live():
        is_safe = self.is_safe_backend()
        backend_name = self.backend.get_name() if hasattr(self, "backend") and self.backend else "sandbox"
        if is_safe:
          self._print(
            "Allow execution? "
            "[bold green]\\[y][/bold green]es / "
            "[bold red]\\[n][/bold red]o / "
            "[bold cyan]\\[w][/bold cyan]hitelist / "
            f"[bold magenta]god[/bold magenta] (auto-allow all scripts in {backend_name}): ",
            end=""
          )
        else:
          self._print(
            "Allow execution? "
            "[bold green]\\[y][/bold green]es / "
            "[bold red]\\[n][/bold red]o / "
            "[bold cyan]\\[w][/bold cyan]hitelist (allow this class of scripts in this session): ",
            end=""
          )
        response = input().strip().lower()
        if response in ("god", "god-mode", "godmode"):
          if is_safe:
            self.god_mode = True
            if hasattr(self, "config"):
              self.config.god_mode = True
            self._print(f"[bold magenta]⚡ God-mode enabled:[/bold magenta] All Python script AST checks bypassed for this session (Sandbox: {backend_name}).")
            logger.info(f"User enabled God-mode in safe sandbox: {backend_name}")
            return True
          else:
            self._print("[bold red]❌ God-mode cannot be enabled on an unsandboxed host backend (requires docker, bwrap, or landlock).[/bold red]")
            return False
        elif response == "g":
          self._print("[bold yellow]Type 'god' to enable God-mode across this session.[/bold yellow]")
          return False
        elif response == 'w':
          self.whitelisted_script_signatures.add(signature)
          logger.info(f"User whitelisted script signature: {signature}")
          return True
        elif response in ('y', 'yes'):
          logger.info("User allowed script execution once")
          return True
        else:
          logger.info("User denied script execution")
          return False
    except (KeyboardInterrupt, EOFError):
      return False

  def confirm_file_change(self, rel_path: str, old_content: str, new_content: str) -> Tuple[bool, Optional[str]]:
    """Prompts the user interactively before modifying a file.

    Returns:
      (approved, feedback):
        - approved: True if changes should be written to disk.
        - feedback: Optional instructions if rejected with comment.
    """
    if self.auto_approve or self.headless or old_content == new_content:
      return True, None

    try:
      with self._pause_live():
        print_diff(rel_path, old_content, new_content)
        self._print(
          f"Apply changes to '[cyan]{rel_path}[/cyan]'? "
          f"[bold green]\\[y][/bold green]es / "
          f"[bold red]\\[n][/bold red]o / "
          f"[bold cyan]\\[c][/bold cyan]omment / "
          f"[bold magenta]\\[a][/bold magenta]uto-approve: ",
          end=""
        )
        resp = input().strip()
        choice = resp.lower()

        if choice in ("", "y", "yes"):
          return True, None
        elif choice in ("a", "auto", "auto-approve", "auto_approve", "all"):
          self.auto_approve = True
          if hasattr(self, "config"):
            self.config.auto_approve = True
          self._print("[bold green]Auto-approve enabled for subsequent changes.[/bold green]")
          return True, None
        elif choice in ("c", "comment"):
          self._print("Enter feedback for the AI: ", end="")
          feedback = input().strip()
          return False, feedback if feedback else "Change rejected by user."
        else:
          return False, None
    except (KeyboardInterrupt, EOFError):
      self._print("\n[yellow]Change aborted by user.[/yellow]")
      return False, None

  def show_whitelist(self):
    """Displays whitelisted paths and their permissions."""
    from chatty.ui import show_whitelist
    show_whitelist(self)

  def show_help(self):
    """Displays formatted CLI usage guide."""
    from chatty.ui import show_help
    show_help(self)

  def show_status(self):
    """Displays configured status parameters."""
    from chatty.ui import show_status
    show_status(self)

  def show_tool_stats(self):
    """Displays statistics on tool and external binary calls."""
    from chatty.ui import show_tool_stats
    show_tool_stats(self)

  def show_tools(self):
    """Lists available filesystem functions."""
    from chatty.ui import show_tools
    show_tools(self)

  def get_rich_status_bar(self):
    """Returns a Rich Table rendering the status bar."""
    from chatty.ui import get_rich_status_bar
    return get_rich_status_bar(self)

  def start_loop(self):
    """Runs the interactive input/output CLI loop."""
    from chatty.ui import start_interactive_loop
    start_interactive_loop(self)

  def _get_autosave_signature(self) -> Tuple[Any, ...]:
    msgs = self._messages
    last_msg = msgs[-1] if msgs else None
    last_len = len(str(last_msg.get("content", ""))) if isinstance(last_msg, dict) else 0
    return (
      len(msgs),
      id(last_msg) if last_msg is not None else None,
      last_len,
      sum(self.tool_calls_count.values()),
      getattr(self, "cumulative_prompt_tokens", 0),
      getattr(self, "cumulative_completion_tokens", 0),
    )

  def save_last_session_if_dirty(self) -> Optional[str]:
    """Saves last-session.json if the session has messages and changed since the last snapshot."""
    if not getattr(self, "_messages", None):
      return None
    sig = self._get_autosave_signature()
    if sig == getattr(self, "_last_autosaved_signature", None):
      return None
    try:
      from chatty.session_cache import save_last_session
      saved_path = save_last_session(self)
      self._last_autosaved_signature = sig
      return saved_path
    except Exception as e:
      logger.warning(f"Failed to periodically auto-save last-session: {e}")
      return None

  def _autosave_loop(self) -> None:
    while not self._autosave_stop_event.is_set():
      interval = getattr(self.config, "autosave_interval", 60)
      if interval <= 0:
        self._autosave_wakeup_event.wait(timeout=5.0)
        self._autosave_wakeup_event.clear()
        continue
      woken = self._autosave_wakeup_event.wait(timeout=float(interval))
      if self._autosave_stop_event.is_set():
        break
      if woken:
        self._autosave_wakeup_event.clear()
        continue
      self.save_last_session_if_dirty()

  def start_autosave(self) -> None:
    """Starts the background periodic auto-save thread if not already running."""
    if self._autosave_thread is not None and self._autosave_thread.is_alive():
      return
    self._autosave_stop_event.clear()
    self._autosave_wakeup_event.clear()
    self._autosave_thread = threading.Thread(
      target=self._autosave_loop,
      name="chatty-autosave",
      daemon=True,
    )
    self._autosave_thread.start()

  def stop_autosave(self) -> None:
    """Stops the background periodic auto-save thread cleanly."""
    stop_event = getattr(self, "_autosave_stop_event", None)
    wakeup_event = getattr(self, "_autosave_wakeup_event", None)
    thread = getattr(self, "_autosave_thread", None)
    if stop_event is not None:
      stop_event.set()
    if wakeup_event is not None:
      wakeup_event.set()
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
      thread.join(timeout=1.0)

  def auto_save_session(self, max_sessions: int = 8) -> Optional[str]:
    """Automatically saves session state to .chatty/cache/ on exit."""
    self.stop_autosave()
    if getattr(self, "_auto_save_handled", False):
      return None
    self._auto_save_handled = True
    try:
      from chatty.session_cache import save_cached_session
      if getattr(self, "_messages", None):
        self.save_last_session_if_dirty()
      saved_path = save_cached_session(self, max_sessions=max_sessions)
      rel_path = os.path.relpath(saved_path, self.sandbox)
      self._print(f"[dim]Session auto-saved to {rel_path} (ID: {self.session_id})[/dim]")
      return saved_path
    except Exception as e:
      logger.warning(f"Failed to auto-save session on exit: {e}")
      return None

  def list_sessions(self) -> List[Dict[str, Any]]:
    """Lists cached sessions in .chatty/cache/."""
    from chatty.session_cache import list_cached_sessions
    return list_cached_sessions(self.sandbox)

  def __enter__(self):
    return self

  def __exit__(self, exc_type, exc_val, exc_tb):
    self.auto_save_session()
    self.cleanup_scratch(prompt=False)
    self.cleanup_background_commands()
    if hasattr(self, "backend") and self.backend:
      self.backend.cleanup()
    if hasattr(self, "mcp_manager") and self.mcp_manager:
      self.mcp_manager.close()
