import contextlib
import json
import logging
import os
import re
from typing import Any, List, Dict

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion, PathCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.filters import completion_is_selected, Condition, is_searching
from prompt_toolkit.application import get_app
from prompt_toolkit.styles import Style
from prompt_toolkit.formatted_text import HTML
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.columns import Columns
from rich.segment import Segment

from chatty.tools import TOOLS_SCHEMA
from chatty.utils import format_short_number

logger = logging.getLogger("chatty")
console = Console()

class LazyMarkdown:
  """A helper that wraps a Markdown string and only parses it when rendered.

  This prevents high CPU usage caused by parsing Markdown on every LLM token chunk.
  """

  def __init__(self, text: str):
    self.text = text
    self._md = None

  def _get_markdown(self) -> Markdown:
    if self._md is None:
      self._md = Markdown(self.text)
    return self._md

  def __rich_console__(self, console: Console, options: Any) -> Any:
    return self._get_markdown().__rich_console__(console, options)

  def __rich_measure__(self, console: Console, options: Any) -> Any:
    return self._get_markdown().__rich_measure__(console, options)


class SegmentsRenderable:
  def __init__(self, lines):
    self.lines = lines

  def __rich_console__(self, console, options):
    for line in self.lines:
      yield from line


class LiveScreenLayout:
  def __init__(self, panels, status_bar):
    self.panels = panels
    self.status_bar = status_bar

  def __rich_console__(self, console, options):
    W = console.width
    H = console.height

    status_bar_height = 1 if self.status_bar is not None else 0
    max_panels_height = max(1, H - status_bar_height - 1)

    # We use an inner width of W - 4 to account for panel borders and padding
    temp_console = Console(width=max(4, W - 4))

    panel_lines = []
    full_heights = []
    for p in self.panels:
      content = p["content"]
      if isinstance(content, str):
        content = LazyMarkdown(content)
      lines = temp_console.render_lines(content, new_lines=True)
      panel_lines.append(lines)
      full_heights.append(len(lines) + 2) # content + borders

    heights = self.allocate_heights(full_heights, max_panels_height)

    rendered_panels = []
    total_panels_height = 0
    for i, p in enumerate(self.panels):
      h = heights[i]
      if h >= 3:
        inner_height = h - 2
        scrolled = panel_lines[i][-inner_height:]
        rendered_panel = Panel(
          SegmentsRenderable(scrolled),
          title=p["title"],
          subtitle=p.get("subtitle"),
          border_style=p["border_style"],
          height=h
        )
        rendered_panels.append(rendered_panel)
        total_panels_height += h

    for rp in rendered_panels:
      yield from console.render(rp, options)

    if self.status_bar is not None:
      yield from console.render(self.status_bar, options)

  def allocate_heights(self, full_heights, max_height):
    n = len(full_heights)
    if n == 0:
      return []
    heights = [0] * n
    # Growing panel (last one) gets priority
    heights[-1] = min(full_heights[-1], max_height)
    if heights[-1] < 3 and full_heights[-1] >= 3:
      heights[-1] = min(3, max_height)

    remaining = max_height - heights[-1]
    for i in range(n - 2, -1, -1):
      if remaining >= 3:
        allocated = min(full_heights[i], remaining)
        if allocated < 3:
          allocated = 0
        heights[i] = allocated
        remaining -= allocated
      else:
        heights[i] = 0
    return heights



@contextlib.contextmanager
def optional_live(renderable, console, enabled=True, **kwargs):
  if enabled:
    from rich.live import Live
    with Live(renderable, console=console, **kwargs) as live:
      yield live
  else:
    class DummyLive:
      def update(self, *args, **kwargs):
        pass

      def stop(self):
        pass

      def start(self):
        pass
    yield DummyLive()


class ChattyCompleter(Completer):
  def __init__(self, commands, session=None):
    self.session = session
    self.commands = sorted(commands)
    self.path_completer = PathCompleter(expanduser=True)

  def _safe_listdir(self):
    try:
      return os.listdir('.')
    except Exception:
      return []

  def get_completions(self, document, complete_event):
    text = document.text_before_cursor
    if text.startswith('/'):
      if ' ' not in text:
        for cmd in self.commands:
          if cmd.startswith(text):
            yield Completion(cmd, start_position=-len(text))
      else:
        parts = text.split(maxsplit=1)
        cmd = parts[0].lower()
        if cmd in ('/load', '/save', '/save_session', '/load_session', '/show', '/view', '/open', '/attach', '/upload'):
          path_text = parts[1] if len(parts) > 1 else ""
          sub_doc = Document(path_text, cursor_position=len(path_text))
          for completion in self.path_completer.get_completions(sub_doc, complete_event):
            yield completion
          if cmd == '/load_session' and self.session and hasattr(self.session, "sandbox"):
            from chatty.session_cache import list_cached_sessions
            sessions = list_cached_sessions(self.session.sandbox)
            prefix = path_text.lower()
            for s in sessions:
              s_id = str(s.get("id", ""))
              meta = f"{s.get('formatted_time', '')} ({s.get('formatted_size', '')})"
              if s_id.lower().startswith(prefix):
                yield Completion(s_id, start_position=-len(path_text), display_meta=meta)
              full_name = f"session_{s_id}"
              if full_name.lower().startswith(prefix) and not s_id.lower().startswith(prefix):
                yield Completion(full_name, start_position=-len(path_text), display_meta=meta)
        elif cmd in ('/model', '/models', '/oracle', '/discovery_model', '/discover_model', '/roundtable_models', '/roundtable_moderator'):
          sub_text = parts[1] if len(parts) > 1 else ""
          is_models_add = (cmd == '/models' and sub_text.startswith('add '))
          is_models_info = (cmd == '/models' and sub_text.startswith('info '))
          if is_models_add or is_models_info or cmd in ('/model', '/oracle', '/discovery_model', '/discover_model', '/roundtable_models', '/roundtable_moderator'):
            if is_models_add:
              prefix = sub_text[4:]
            elif is_models_info:
              prefix = sub_text[5:]
            else:
              prefix = sub_text
            if self.session and getattr(self.session, "available_models", None):
              for m in self.session.available_models:
                m_id = m.get("id", "")
                if m_id.startswith(prefix):
                  yield Completion(m_id, start_position=-len(prefix))
    else:
      if text and not text.endswith(' ') and not text.endswith('\n'):
        at_match = re.search(r'(?:^|[\s(\[{<,;])@(?:"([^"]*)|(?:\'([^\']*))|([^\s]*))$', text)
        if at_match:
          path_query = at_match.group(1) or at_match.group(2) or at_match.group(3) or ""
          sub_doc = Document(path_query, cursor_position=len(path_query))
          for completion in self.path_completer.get_completions(sub_doc, complete_event):
            yield completion
        else:
          words = text.split()
          if words:
            last_word = words[-1]
            if '/' in last_word or '.' in last_word or '~' in last_word or any(
                entry.startswith(last_word) for entry in self._safe_listdir()
            ):
              sub_doc = Document(last_word, cursor_position=len(last_word))
              for completion in self.path_completer.get_completions(sub_doc, complete_event):
                yield completion


def show_whitelist(session: Any):
  """Displays whitelisted paths and their permissions."""
  table = Table(title="Whitelisted Paths", show_header=True, header_style="bold magenta")
  table.add_column("Path", style="cyan")
  table.add_column("Permissions", style="green")

  if not session.allowed_ro_paths and not session.allowed_rw_paths:
    table.add_row("(No whitelisted paths)", "")
  else:
    for path in sorted(session.allowed_ro_paths):
      table.add_row(path, "Read-Only (RO)")
    for path in sorted(session.allowed_rw_paths):
      table.add_row(path, "Read-Write (RW)")

  session._print(table)


def show_help(session: Any):
  """Displays formatted CLI usage guide."""
  table = Table(title="Slash Commands", show_header=True, header_style="bold magenta")
  table.add_column("Command", style="cyan")
  table.add_column("Description", style="white")

  rows = [
    ("/help", "Show this help screen"),
    ("/status", "Display current session configuration"),
    ("/tool_stats", "Show statistics on tool and external binary calls"),
    ("/provider [ollama|openrouter]", "View or switch the LLM backend provider"),
    ("/model [ID|name]", "View or switch the current LLM model by ID or name"),
    ("/models [add <name> | remove <ID/name> | available [--refresh] | search <query> | info <ID/name>]", "List, add, remove, search, or view details of LLM models"),
    ("/oracle [name]", "View or switch the oracle model used for suggestions"),
    ("/roundtable <problem> / /deliberate", "Run multi-model expert round table deliberation on a problem"),
    ("/roundtable_models [models]", "View or configure the models used in the round table panel"),
    ("/roundtable_moderator [name]", "View or switch the round table moderator model"),
    ("/roundtable_log", "Display the audit log from the last round table deliberation"),
    ("/discover <task>", "Run discovery agent to scout codebase context for a task"),
    ("/discovery_model [name] / /discover_model", "View or switch the model used for discovery"),
    ("/research <query> / /web_research", "Run web scout agent to research online documentation or issues"),
    ("/sandbox [path]", "View or change the sandbox directory path"),
    ("/context [tokens]", "View or modify the history token limit"),
    ("/loops [iterations]", "View or modify the max sequential tool loops limit"),
    ("/api_key [key]", "Configure the OpenRouter API Key"),
    ("/system [text]", "View or edit the system instructions"),
    ("/load <path> [append|replace]", "Load system prompt guidelines from a file"),
    ("/save_session <path>", "Save the entire session status to a JSON file"),
    ("/load_session <path|ID>", "Load a saved session status from a JSON file or cached session ID"),
    ("/list_sessions", "List cached auto-saved sessions with ID, timestamp, and size"),
    ("/history [N]", "View message records or show the N-th entry in detail"),
    ("/undo [count]", "Undo the last conversation turn(s)"),
    ("/pop <index>", "Truncate history from index (1-based) onwards"),
    ("/tools", "List available sandbox tools and schemas"),
    ("/find_symbol <name>", "Search the global project-wide index for any symbol"),
    ("/repo_map [refresh] / /map", "Display the Tree-Sitter repository map"),
    ("/whitelist [add <path> [ro|rw] | remove <path> | clear]", "Manage whitelisted out-of-sandbox paths"),
    ("/skill [NAME...|clear]", "Load skill(s) on-demand or clear explicitly loaded skills"),
    ("/config [key=value]", "List, view, or change configuration parameters live"),
    ("/auto_approve [on|off]", "Toggle or set interactive file change approval"),
    ("/god_mode [on|off]", "Toggle God-mode Python AST execution in safe sandboxes"),
    ("/mcp [list|reload]", "Inspect or reload Model Context Protocol (MCP) servers and tools"),
    ("/clear / /reset", "Clear conversation memory"),
    ("/compress [N]", "Summarize history, clear context, reload summary, keeping N (default 4) recent messages"),
    ("/copy [index|all] / /clip", "Copy a code block or full response to clipboard"),
    ("/write <path> [idx|all] / /save_code", "Write a code block or full response to a file"),
    ("/save_response <path> / /save_reply", "Save the entire last AI response to a file"),
    ("/show <path>", "Read and render a Markdown file beautifully in the terminal"),
    ("/view <path> / /open", "Open an image, SVG, PDF, or CAD asset in the desktop viewer"),
    ("/attach <path> [--pages N] / /upload", "Stage a PDF, image, or SVG attachment for multimodal vision"),
    ("/docker [command] / /container", "Execute a command (or inspect status) inside the Docker companion container"),
    ("/bwrap [status|reset] / /bubblewrap", "Inspect Bubblewrap sandbox status or reset writable mounts"),
    ("/task [list|show|kill] / /tasks", "Manage background tasks (list, show output, terminate)"),
    ("/exit / /quit", "Exit the application"),
  ]

  # Sort by command name alphabetically (case-insensitively)
  rows.sort(key=lambda r: r[0].lower())

  for cmd, desc in rows:
    table.add_row(cmd, desc)

  session._print(table)
  session._print("\n[bold cyan]Tip:[/bold cyan] Reference files inline using [bold]@path[/bold] (e.g. [green]@drawing.pdf[/green], [green]@blueprint.pdf:1-2[/green], [green]@schema.png[/green]) to stage attachments automatically.")


def show_status(session: Any):
  """Displays configured status parameters."""
  table = Table(title="Active Session Status", show_header=False)
  table.add_column("Parameter", style="bold cyan")
  table.add_column("Value", style="green")
  table.add_row("Provider", session.provider)
  table.add_row("Model", session.model)
  table.add_row("Oracle Model", str(session.get_oracle_model()) if session.get_oracle_model() else "Not configured")
  rt_models = session.get_roundtable_models() if hasattr(session, "get_roundtable_models") else []
  if isinstance(rt_models, (list, tuple)):
    rt_str = ", ".join(str(m) for m in rt_models) if rt_models else "Default"
  else:
    rt_str = str(rt_models) if rt_models else "Default"
  table.add_row("Round Table Panel", rt_str)
  rt_mod = session.get_roundtable_moderator() if hasattr(session, "get_roundtable_moderator") else None
  table.add_row("Round Table Moderator", str(rt_mod) if rt_mod else "Default")
  table.add_row("Discovery Model", str(session.get_discovery_model()) if session.get_discovery_model() else "Not configured")
  table.add_row("Discovery Loops", f"{session.discovery_loops} loops")
  table.add_row("Sandbox Path", session.sandbox)

  backend = getattr(session, "backend", None)
  backend_name = backend.get_name() if backend else "none"
  table.add_row("Execution Backend", backend_name)
  if backend_name == "docker":
    table.add_row("Docker Container", getattr(backend, "container_name", "Unknown"))
    table.add_row("Docker Image", getattr(backend, "image", "Unknown"))
    if getattr(backend, "docker_host", None):
      table.add_row("Docker Host", backend.docker_host)
    docker_network = getattr(backend, "docker_network", None)
    if isinstance(docker_network, str) and docker_network:
      table.add_row("Docker Network", docker_network)
  elif backend_name == "bwrap":
    try:
      sbox_info = backend.get_status()
      table.add_row("Bubblewrap Sbox", sbox_info.get("sbox_dir", "Unknown"))
      table.add_row("OverlayFS /usr", "Enabled" if getattr(backend, "enable_overlay", True) else "Disabled")
    except Exception:
      pass

  table.add_row("Context Limit", f"{session.context_size} tokens")
  ratio = getattr(session, "token_to_char_ratio", 0.25)
  if isinstance(ratio, (int, float)):
    table.add_row("Token/Char Ratio", f"{ratio:.2f}")
  table.add_row("Max Loop Iterations", f"{session.max_loops} loops")
  prof = getattr(session, "profile", "coder")
  table.add_row("Agent Profile", prof if isinstance(prof, str) else "coder")
  table.add_row("Auto Approve", "Enabled" if getattr(session, "auto_approve", False) else "Disabled")
  backend_name = session.backend.get_name() if hasattr(session, "backend") and session.backend else "local"
  god_active = getattr(session, "god_mode", False)
  table.add_row("God Mode", f"Enabled (Sandbox: {backend_name})" if god_active else "Disabled")
  mcp_manager = getattr(session, "mcp_manager", None)
  mcp_count = len(mcp_manager.clients) if mcp_manager else 0
  table.add_row("MCP Servers", f"{mcp_count} configured" if mcp_count else "None")
  table.add_row("Repo Map", f"{'Enabled' if session.repo_map else 'Disabled'} (budget: {session.repo_map_tokens} tokens)")
  table.add_row("API Request Delay", f"{session.api_delay} seconds")
  table.add_row("API Request Timeout", f"{session.api_timeout} seconds")
  table.add_row("Oracle Request Timeout", f"{getattr(session, 'oracle_timeout', 180.0)} seconds")
  disc_timeout = getattr(session, "discovery_timeout", None) or session.api_timeout
  table.add_row("Discovery Request Timeout", f"{disc_timeout} seconds")
  table.add_row("Total Messages", str(len(session.messages)))

  # Display current model usage
  model_usage = getattr(session, "model_usage", {})
  cur_usage = model_usage.get(session.model, {"prompt_tokens": 0, "completion_tokens": 0})
  cur_total = cur_usage.get("prompt_tokens", 0) + cur_usage.get("completion_tokens", 0)
  table.add_row(f"Usage ({session.model})", f"{cur_total} (Input: {cur_usage.get('prompt_tokens', 0)}, Output: {cur_usage.get('completion_tokens', 0)})")

  # Display total session usage
  session_prompt = sum(u.get("prompt_tokens", 0) for u in model_usage.values())
  session_completion = sum(u.get("completion_tokens", 0) for u in model_usage.values())
  session_total = session_prompt + session_completion
  table.add_row("Session Total Tokens", f"{session_total} (Input: {session_prompt}, Output: {session_completion})")

  # Display breakdown for other models if any
  other_models = [m for m in model_usage if m != session.model]
  for m in other_models:
    u = model_usage[m]
    t = u.get("prompt_tokens", 0) + u.get("completion_tokens", 0)
    table.add_row(f"  └─ Usage ({m})", f"{t} (Input: {u.get('prompt_tokens', 0)}, Output: {u.get('completion_tokens', 0)})")

  session._print(table)


def show_tool_stats(session: Any):
  """Displays statistics on tool and external binary calls."""
  # Tool calls table
  tool_table = Table(title="Tool Execution Stats", show_header=True, header_style="bold yellow")
  tool_table.add_column("Tool Name", style="cyan")
  tool_table.add_column("Call Count", style="green", justify="right")

  sorted_tools = sorted(session.tool_calls_count.items(), key=lambda x: (-x[1], x[0]))
  total_tool_calls = sum(session.tool_calls_count.values())

  for name, count in sorted_tools:
    tool_table.add_row(name, str(count))

  if not sorted_tools:
    tool_table.add_row("[dim]No tools called yet[/dim]", "0")
  else:
    tool_table.add_section()
    tool_table.add_row("[bold]Total Tool Calls[/bold]", f"[bold]{total_tool_calls}[/bold]")

  # External binary table
  bin_table = Table(title="External Binary Execution Stats", show_header=True, header_style="bold magenta")
  bin_table.add_column("Binary Name", style="cyan")
  bin_table.add_column("Call Count", style="green", justify="right")

  sorted_bins = sorted(session.external_binaries_breakdown.items(), key=lambda x: (-x[1], x[0]))

  for name, count in sorted_bins:
    bin_table.add_row(name, str(count))

  if not sorted_bins:
    bin_table.add_row("[dim]No external binaries executed yet[/dim]", "0")
  else:
    bin_table.add_section()
    bin_table.add_row("[bold]Total Binary Calls[/bold]", f"[bold]{session.external_binaries_count}[/bold]")

  session._print(Columns([tool_table, bin_table], equal=False, expand=True))


def show_tools(session: Any):
  """Lists available filesystem functions."""
  table = Table(title="Available Sandboxed Tools", show_header=True, header_style="bold yellow")
  table.add_column("Tool Name", style="cyan")
  table.add_column("Description", style="white")
  sorted_tools = sorted(TOOLS_SCHEMA, key=lambda t: t["function"]["name"])
  for tool in sorted_tools:
    func = tool["function"]
    table.add_row(func["name"], func["description"])

  if hasattr(session, "mcp_manager") and session.mcp_manager:
    mcp_tools = sorted(session.mcp_manager.get_tools_schema(), key=lambda t: t["function"]["name"])
    for tool in mcp_tools:
      func = tool["function"]
      table.add_row(func["name"], func["description"])

  session._print(table)


def get_rich_status_bar(session: Any):
  """Returns a Rich Table rendering the status bar."""
  if not hasattr(session, "_cached_history_tokens") or session._cached_history_tokens is None:
    session._cached_history_tokens = session._calculate_tokens_for_messages(session.prune_history(log=False))

  total_tokens = session._cached_history_tokens
  context_str = f"{format_short_number(total_tokens)}/{format_short_number(session.context_size)}"
  model_usage = session.model_usage.get(session.model, {"prompt_tokens": 0, "completion_tokens": 0}) if hasattr(session, "model_usage") else {"prompt_tokens": 0, "completion_tokens": 0}
  prompt_tokens = model_usage.get("prompt_tokens", 0)
  completion_tokens = model_usage.get("completion_tokens", 0)
  usage_str = f"{format_short_number(prompt_tokens)}/{format_short_number(completion_tokens)}"

  table = Table(
    show_header=False,
    show_edge=False,
    show_lines=False,
    box=None,
    padding=0,
    expand=True,
    style="#e0e0e0 on #222222"
  )
  table.add_column()
  table.add_row(Text.from_markup(
    f" [bold]Model:[/bold] [green]{session.provider}[/green]:[yellow]{session.model}[/yellow] |"
    f" [bold]Context:[/bold] {context_str} |"
    f" [bold]Usage (I/O):[/bold] {usage_str} |"
    f" [bold]Loops:[/bold] [cyan]{session.current_loop}/{session.max_loops}[/cyan] "
  ))
  return table


def start_interactive_loop(session: Any):
  """Runs the interactive input/output CLI loop."""
  if session.headless:
    raise RuntimeError("Cannot start interactive prompt loop in headless mode.")
  # Create keybindings for multiline submissions
  kb = KeyBindings()

  @kb.add('escape', 'enter')
  def _(event):
    event.current_buffer.insert_text('\n')

  @Condition
  def is_exact_command():
    app = get_app()
    if app and app.current_buffer:
      text = app.current_buffer.text.strip().lower()
      return text in session._commands
    return False

  @kb.add('enter', filter=(~completion_is_selected | is_exact_command) & ~is_searching)
  def _(event):
    event.current_buffer.validate_and_handle()

  # File history tracking
  history_file = os.path.expanduser("~/.agent_chat_history")
  toolbar_style = Style.from_dict({
    'bottom-toolbar': 'bg:#222222 fg:#e0e0e0 noreverse',
  })
  completer = ChattyCompleter(session._commands.keys(), session=session)
  prompt_session = PromptSession(
    history=FileHistory(history_file),
    key_bindings=kb,
    style=toolbar_style,
    completer=completer
  )

  # Display starting banner
  session._print(Panel(
    "[bold green]Welcome to the Sandboxed AI Chatbot CLI![/bold green]\n"
    "This script interfaces with Ollama and OpenRouter and restricts file write operations to the sandbox.\n"
    "Type [cyan]/help[/cyan] to display slash commands.\n"
    "Press [cyan]Ctrl+D[/cyan] or type [cyan]/exit[/cyan] to exit.",
    title="Chatty Sandboxed Chatbot",
    border_style="magenta"
  ))

  def get_bottom_toolbar():
    active_messages = session.prune_history(log=False)
    total_tokens = session._calculate_tokens_for_messages(active_messages)
    context_str = f"{format_short_number(total_tokens)}/{format_short_number(session.context_size)}"
    model_usage = session.model_usage.get(session.model, {"prompt_tokens": 0, "completion_tokens": 0}) if hasattr(session, "model_usage") else {"prompt_tokens": 0, "completion_tokens": 0}
    prompt_tokens = model_usage.get("prompt_tokens", 0)
    completion_tokens = model_usage.get("completion_tokens", 0)
    usage_str = f"{format_short_number(prompt_tokens)}/{format_short_number(completion_tokens)}"

    attach_part = ""
    staged = getattr(session, "staged_attachments", None)
    if staged:
      attach_part = f"| <b>Attached:</b> <ansimagenta>{len(staged)} item(s)</ansimagenta> "

    return HTML(
      f" <b>Model:</b> <ansigreen>{session.provider}</ansigreen>:<ansiyellow>{session.model}</ansiyellow> |"
      f" <b>Context:</b> {context_str} |"
      f" <b>Usage (I/O):</b> {usage_str} |"
      f" <b>Loops:</b> <ansicyan>{session.current_loop}/{session.max_loops}</ansicyan> "
      f"{attach_part}"
    )

  def prompt_continuation(width, line_number, is_soft_wrap):
    return ""

  session.show_status()

  if hasattr(session, "list_sessions"):
    try:
      cached_sessions = session.list_sessions()
      last_sess = next((s for s in cached_sessions if s.get("id") == "last-session"), None)
      if last_sess:
        session._print(
          f"[dim]Last session available ({last_sess['formatted_time']}, {last_sess['formatted_size']}) "
          "— run /load_session last-session to resume.[/dim]"
        )
    except Exception:
      pass

  while True:
    # Format interactive prompt dynamically
    prompt_html = "&gt; "

    try:
      # Read user input
      user_input = prompt_session.prompt(
        HTML(prompt_html),
        multiline=True,
        prompt_continuation=prompt_continuation,
        bottom_toolbar=get_bottom_toolbar
      )

      # Check for empty input
      if not user_input.strip():
        continue

      # Check for slash commands
      if user_input.strip().startswith("/"):
        logger.info(f"Slash Command: {user_input.strip()}")
        should_continue = session.handle_command(user_input)
        if not should_continue:
          break
        continue

      # Append user query to history and execute loop
      logger.info(f"User Input: {user_input}")
      session.add_user_message(user_input)
      session.run_llm_cycle()

    except KeyboardInterrupt:
      # Handle Ctrl+C (clear current input or confirm exit)
      session._print("\n[yellow]KeyboardInterrupt (Ctrl+C). Type /exit to quit.[/yellow]")
    except EOFError:
      # Handle Ctrl+D
      session.auto_save_session()
      session.cleanup_scratch(prompt=True)
      session.cleanup_background_commands()
      session._print("\n[bold green]Goodbye![/bold green]")
      break
    except Exception as e:
      logger.exception("Unexpected error in CLI loop")
      session._print(f"[bold red]Unexpected error in CLI loop:[/bold red] {str(e)}")
