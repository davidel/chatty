from typing import Dict, Any, Callable
import os

from chatty.tools.file_ops import (
  tool_move_file,
  tool_copy_file,
  tool_delete_file,
  tool_delete_directory,
  tool_make_directory,
  tool_list_dir,
  tool_read_file,
  tool_hex_dump,
  tool_write_file,
  tool_patch_file,
  tool_format_file,
  tool_get_file_info,
  tool_list_file_backups,
  tool_read_file_backup
)
from chatty.tools.search_ops import tool_search_grep, tool_locate_files
from chatty.tools.web_ops import tool_fetch_url, tool_search_web
from chatty.tools.system_ops import tool_sleep, tool_ask_question


def handle_move_file(arguments: Dict[str, Any], session: Any) -> str:
  src = arguments.get("src")
  dest = arguments.get("dest")
  if not src or not dest:
    return "Error: Missing parameters 'src' and/or 'dest'."
  return tool_move_file(session.sandbox, src, dest)


def handle_copy_file(arguments: Dict[str, Any], session: Any) -> str:
  src = arguments.get("src")
  dest = arguments.get("dest")
  if not src or not dest:
    return "Error: Missing parameters 'src' and/or 'dest'."
  return tool_copy_file(session.sandbox, src, dest)


def handle_delete_file(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  return tool_delete_file(session.sandbox, path)


def handle_delete_directory(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  recursive = bool(arguments.get("recursive", False))
  return tool_delete_directory(session.sandbox, path, recursive)


def handle_make_directory(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  return tool_make_directory(session.sandbox, path)


def handle_run_tests(arguments: Dict[str, Any], session: Any) -> str:
  return session.tool_run_tests(arguments.get("command"))


def handle_list_dir(arguments: Dict[str, Any], session: Any) -> str:
  return tool_list_dir(session.sandbox, arguments.get("path", "."), max_items=session.max_dir_items)


def handle_read_file(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  try:
    start_line = int(arguments.get("start_line")) if arguments.get("start_line") is not None else None
    end_line = int(arguments.get("end_line")) if arguments.get("end_line") is not None else None
  except (ValueError, TypeError):
    return "Error: start_line and end_line must be valid integers."
  line_numbers = bool(arguments.get("line_numbers")) if arguments.get("line_numbers") is not None else False
  return tool_read_file(session.sandbox, path, start_line, end_line, max_chars=session.max_read_chars, line_numbers=line_numbers)


def handle_hex_dump(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  try:
    start_offset = int(arguments.get("start_offset")) if arguments.get("start_offset") is not None else 0
    size = int(arguments.get("size")) if arguments.get("size") is not None else 256
  except (ValueError, TypeError):
    return "Error: start_offset and size must be valid integers."
  format_type = arguments.get("format", "canonical")
  try:
    word_size = int(arguments.get("word_size")) if arguments.get("word_size") is not None else 8
  except (ValueError, TypeError):
    return "Error: word_size must be a valid integer."
  endian = arguments.get("endian", "little")
  signed = bool(arguments.get("signed", False))
  return tool_hex_dump(session.sandbox, path, start_offset, size, format_type, word_size, endian, signed)


def handle_write_file(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  content = arguments.get("content")
  append = bool(arguments.get("append", False))
  if not path or content is None:
    return "Error: Missing parameters 'path' and 'content'."
  return tool_write_file(session.sandbox, path, content, append=append, session=session)


def handle_patch_file(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  patch = arguments.get("patch")
  search = arguments.get("search")
  replace = arguments.get("replace")
  dry_run = bool(arguments.get("dry_run", False))
  
  if not path:
    return "Error: Missing parameter 'path'."

  if patch is not None and (search is not None or replace is not None):
    if (
      search is None
      and replace is not None
      and patch.lstrip().startswith("<<<<<<< SEARCH")
      and "=======" not in patch
      and ">>>>>>> REPLACE" not in patch
    ):
      stripped = patch.lstrip()
      newline_idx = stripped.find("\n")
      if newline_idx != -1:
        recovered_search = stripped[newline_idx + 1:]
        synthetic_patch = f"<<<<<<< SEARCH\n{recovered_search}\n=======\n{replace}\n>>>>>>> REPLACE"
        return tool_patch_file(session.sandbox, path, synthetic_patch, dry_run=dry_run, session=session)
    return (
      "Error: Do not mix 'patch' with 'search'/'replace'. "
      "Use either 'patch' (with full <<<<<<< SEARCH / ======= / >>>>>>> REPLACE blocks) "
      "or 'search' and 'replace'."
    )
    
  if patch is not None:
    return tool_patch_file(session.sandbox, path, patch, dry_run=dry_run, session=session)
  elif search is not None and replace is not None:
    synthetic_patch = f"<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE"
    return tool_patch_file(session.sandbox, path, synthetic_patch, dry_run=dry_run, session=session)
  else:
    return "Error: Must specify either 'patch' or both 'search' and 'replace'."


def handle_format_file(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  paths = arguments.get("paths")
  formatter = arguments.get("formatter")
  config_path = arguments.get("config_path")
  if not path and not paths:
    return "Error: Missing parameter 'path' or 'paths'."
  return tool_format_file(session.sandbox, path=path, formatter=formatter, config_path=config_path, session=session, paths=paths)


def handle_search_grep(arguments: Dict[str, Any], session: Any) -> str:
  pattern = arguments.get("pattern")
  path = arguments.get("path", ".")
  line_numbers = arguments.get("line_numbers", False)
  if not pattern:
    return "Error: Missing parameter 'pattern'."
  return tool_search_grep(session.sandbox, pattern, path, max_results=session.max_grep_results, line_numbers=line_numbers)


def handle_run_command(arguments: Dict[str, Any], session: Any) -> str:
  command = arguments.get("command")
  if not command:
    return "Error: Missing parameter 'command'."
  output_filter = arguments.get("output_filter")
  tail_lines = arguments.get("tail_lines")
  head_lines = arguments.get("head_lines")
  if tail_lines is not None:
    try:
      tail_lines = int(tail_lines)
    except (ValueError, TypeError):
      return "Error: tail_lines must be a valid integer."
  if head_lines is not None:
    try:
      head_lines = int(head_lines)
    except (ValueError, TypeError):
      return "Error: head_lines must be a valid integer."
  combine_stderr = arguments.get("combine_stderr", False)
  if isinstance(combine_stderr, str):
    combine_stderr = combine_stderr.lower() in ("true", "1", "yes")
  else:
    combine_stderr = bool(combine_stderr)
  return session.tool_run_command(command, output_filter=output_filter, tail_lines=tail_lines, head_lines=head_lines, combine_stderr=combine_stderr)


def handle_check_background_command(arguments: Dict[str, Any], session: Any) -> str:
  task_id = arguments.get("task_id")
  if not task_id:
    return "Error: Missing parameter 'task_id'."
  timeout = arguments.get("timeout")
  if timeout is not None:
    try:
      timeout = float(timeout)
    except (ValueError, TypeError):
      return "Error: timeout must be a valid number."
  output_filter = arguments.get("output_filter")
  tail_lines = arguments.get("tail_lines")
  head_lines = arguments.get("head_lines")
  if tail_lines is not None:
    try:
      tail_lines = int(tail_lines)
    except (ValueError, TypeError):
      return "Error: tail_lines must be a valid integer."
  if head_lines is not None:
    try:
      head_lines = int(head_lines)
    except (ValueError, TypeError):
      return "Error: head_lines must be a valid integer."
  return session.tool_check_background_command(
    task_id,
    timeout=timeout,
    output_filter=output_filter,
    tail_lines=tail_lines,
    head_lines=head_lines
  )


def handle_kill_process(arguments: Dict[str, Any], session: Any) -> str:
  task_id = arguments.get("task_id")
  if not task_id:
    return "Error: Missing parameter 'task_id'."
  return session.tool_kill_process(task_id)


def handle_peek_task_output(arguments: Dict[str, Any], session: Any) -> str:
  task_id = arguments.get("task_id")
  if not task_id:
    return "Error: Missing parameter 'task_id'."
  tail_lines = arguments.get("tail_lines", 20)
  if tail_lines is not None:
    try:
      tail_lines = int(tail_lines)
    except (ValueError, TypeError):
      return "Error: tail_lines must be a valid integer."
  head_lines = arguments.get("head_lines")
  if head_lines is not None:
    try:
      head_lines = int(head_lines)
    except (ValueError, TypeError):
      return "Error: head_lines must be a valid integer."
  output_filter = arguments.get("output_filter")
  return session.tool_peek_task_output(task_id, tail_lines=tail_lines, output_filter=output_filter, head_lines=head_lines)


def handle_locate_files(arguments: Dict[str, Any], session: Any) -> str:
  pattern = arguments.get("pattern")
  path = arguments.get("path", ".")
  if not pattern:
    return "Error: Missing parameter 'pattern'."
  return tool_locate_files(session.sandbox, pattern, path)


def handle_get_file_info(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  return tool_get_file_info(session.sandbox, path)


def handle_list_file_backups(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  return tool_list_file_backups(session.sandbox, path)


def handle_read_file_backup(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  try:
    timestamp = int(arguments.get("timestamp"))
  except (ValueError, TypeError):
    return "Error: timestamp must be a valid integer."
  try:
    start_line = int(arguments.get("start_line")) if arguments.get("start_line") is not None else None
    end_line = int(arguments.get("end_line")) if arguments.get("end_line") is not None else None
  except (ValueError, TypeError):
    return "Error: start_line and end_line must be valid integers."
  line_numbers = bool(arguments.get("line_numbers")) if arguments.get("line_numbers") is not None else False
  return tool_read_file_backup(
    session.sandbox,
    path,
    timestamp,
    start_line=start_line,
    end_line=end_line,
    max_chars=session.max_read_chars,
    line_numbers=line_numbers
  )



def handle_fetch_url(arguments: Dict[str, Any], session: Any) -> str:
  url = arguments.get("url")
  if not url:
    return "Error: Missing parameter 'url'."
  return tool_fetch_url(url, max_chars=session.max_url_chars, sandbox_path=session.sandbox)


def handle_sleep(arguments: Dict[str, Any], session: Any) -> str:
  if session and getattr(session, "background_commands", None):
    active_tasks = [
      tid for tid, task in session.background_commands.items()
      if task.get("status") is None and (not task.get("proc") or task["proc"].poll() is None)
    ]
    if active_tasks:
      return (
        f"Error: Using the 'sleep' tool is prohibited while background tasks ({', '.join(active_tasks)}) are active. "
        "To wait for background commands to progress or finish, you MUST call 'check_background_command' "
        "with the 'timeout' parameter instead."
      )
  seconds = arguments.get("seconds")
  if seconds is None:
    return "Error: Missing parameter 'seconds'."
  try:
    seconds = float(seconds)
  except (ValueError, TypeError):
    return "Error: seconds must be a valid number."
  return tool_sleep(seconds)


def handle_ask_question(arguments: Dict[str, Any], session: Any) -> str:
  question = arguments.get("question")
  if not question:
    return "Error: Missing parameter 'question'."
  options = arguments.get("options")
  multiple = bool(arguments.get("multiple", False))
  return tool_ask_question(question, options, multiple)


def handle_search_web(arguments: Dict[str, Any], session: Any) -> str:
  query = arguments.get("query")
  if not query:
    return "Error: Missing parameter 'query'."
  try:
    max_results = int(arguments.get("max_results", 10))
  except (ValueError, TypeError):
    max_results = 10
  return tool_search_web(query, max_results)


def handle_get_outline(arguments: Dict[str, Any], session: Any) -> str:
  path = arguments.get("path")
  if not path:
    return "Error: Missing parameter 'path'."
  from chatty.tools.code_intel import SymbolExtractor
  lsp_client = getattr(session, "lsp_client", None)
  extractor = SymbolExtractor(session.sandbox, lsp_client)
  symbols = extractor.get_outline(path)
  if not symbols:
    return f"No symbols found or file could not be parsed for '{path}'."
  lines = [f"Outline of '{path}':"]
  for sym in symbols:
    parent_part = f" (in Class {sym['parent']})" if sym.get("parent") else ""
    lines.append(f"  - [{sym['type'].upper()}] {sym['name']}{parent_part} at line {sym['line']}")
  return "\n".join(lines)


def handle_find_symbol(arguments: Dict[str, Any], session: Any) -> str:
  name = arguments.get("name")
  if not name:
    return "Error: Missing parameter 'name'."
  from chatty.tools.code_intel import SymbolExtractor
  lsp_client = getattr(session, "lsp_client", None)
  extractor = SymbolExtractor(session.sandbox, lsp_client)
  matches = extractor.find_symbol(name)
  if not matches:
    return f"No matches found for symbol '{name}'."
  lines = [f"Found {len(matches)} match(es) for symbol '{name}':"]
  for match in matches:
    parent_part = f" (in Class {match['parent']})" if match.get("parent") else ""
    lines.append(f"  - {match['path']}:{match['line']} ({match['type']}{parent_part})")
  return "\n".join(lines)


def handle_ask_oracle(arguments: Dict[str, Any], session: Any) -> str:
  query = arguments.get("query")
  if not query:
    return "Error: Missing parameter 'query'."
  return session.consult_oracle(query)


def handle_ask_roundtable(arguments: Dict[str, Any], session: Any) -> str:
  query = arguments.get("query", "").strip()
  if not query:
    return "Error: Missing parameter 'query'."
  max_rounds = arguments.get("max_rounds", 3)
  try:
    max_rounds = int(max_rounds)
  except Exception:
    max_rounds = 3
  relevant_files = arguments.get("relevant_files")
  if relevant_files and not isinstance(relevant_files, list):
    relevant_files = [str(relevant_files)]
  context = arguments.get("context", "")
  return session.run_roundtable(
    query,
    max_rounds=max_rounds,
    relevant_files=relevant_files,
    context=context
  )


def handle_discover_context(arguments: Dict[str, Any], session: Any) -> str:
  task = arguments.get("task", "").strip()
  if not task:
    return "Error: Missing parameter 'task'."
  from chatty.discovery import run_discovery
  return run_discovery(session, task)


def handle_web_research(arguments: Dict[str, Any], session: Any) -> str:
  query = arguments.get("query", "").strip()
  if not query:
    return "Error: Missing parameter 'query'."
  from chatty.discovery import run_web_research
  return run_web_research(session, query)


TOOL_REGISTRY: Dict[str, Callable[[Dict[str, Any], Any], str]] = {
  "move_file": handle_move_file,
  "copy_file": handle_copy_file,
  "delete_file": handle_delete_file,
  "delete_directory": handle_delete_directory,
  "make_directory": handle_make_directory,
  "run_tests": handle_run_tests,
  "list_dir": handle_list_dir,
  "read_file": handle_read_file,
  "hex_dump": handle_hex_dump,
  "write_file": handle_write_file,
  "patch_file": handle_patch_file,
  "format_file": handle_format_file,
  "search_grep": handle_search_grep,
  "run_command": handle_run_command,
  "check_background_command": handle_check_background_command,
  "kill_process": handle_kill_process,
  "peek_task_output": handle_peek_task_output,
  "peek_command_output": handle_peek_task_output,
  "peek-command-output": handle_peek_task_output,
  "locate_files": handle_locate_files,
  "get_file_info": handle_get_file_info,
  "list_file_backups": handle_list_file_backups,
  "read_file_backup": handle_read_file_backup,
  "fetch_url": handle_fetch_url,
  "sleep": handle_sleep,
  "ask_question": handle_ask_question,
  "search_web": handle_search_web,
  "ask_oracle": handle_ask_oracle,
  "ask_roundtable": handle_ask_roundtable,
  "discover_context": handle_discover_context,
  "web_research": handle_web_research,
  "get_outline": handle_get_outline,
  "find_symbol": handle_find_symbol,
}
