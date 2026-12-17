import os
import time
import shutil
import json
import subprocess
import shlex
import re
import difflib
import glob
import fnmatch
from typing import List, Dict, Any, Tuple, Optional, Union, Sequence

from chatty.safety import (
  get_safe_path,
  is_text_file,
  count_lines,
  active_session_var,
  load_ignore_patterns,
  is_path_ignored
)
from chatty.utils import print_diff, record_command_binaries
from chatty.backup import backup_file


def make_file_preview(safe_p: str, highlight_ranges: List[Tuple[int, int]], context_lines: int = 5) -> str:
  """Generates a line-numbered preview of the file.

  If the file has <= 100 lines, shows the whole file with line numbers.
  Otherwise, shows context around the specified highlight ranges.
  """
  try:
    with open(safe_p, 'r', encoding='utf-8', errors='replace') as f:
      lines = f.readlines()

    total_lines = len(lines)
    if total_lines <= 100:
      preview_content = "".join(f"{idx + 1}: {line}" for idx, line in enumerate(lines))
      return f"File '{os.path.basename(safe_p)}' now has {total_lines} lines:\n```\n{preview_content}```"

    # Large file, compile windows
    show_lines = set()
    for start, end in highlight_ranges:
      s = max(1, start - context_lines)
      e = min(total_lines, end + context_lines)
      for i in range(s, e + 1):
        show_lines.add(i)

    sorted_show = sorted(list(show_lines))
    if not sorted_show:
      return f"File '{os.path.basename(safe_p)}' now has {total_lines} lines."

    chunks = []
    current_chunk = []
    for line_num in sorted_show:
      if not current_chunk:
        current_chunk.append(line_num)
      elif line_num == current_chunk[-1] + 1:
        current_chunk.append(line_num)
      else:
        chunks.append(current_chunk)
        current_chunk = [line_num]
    if current_chunk:
      chunks.append(current_chunk)

    preview_parts = []
    last_end = 0
    for chunk in chunks:
      start = chunk[0]
      end = chunk[-1]
      if start > last_end + 1:
        preview_parts.append(f"... (lines {last_end+1}-{start-1} truncated) ...\n")
      chunk_str = "".join(f"{num}: {lines[num-1]}" for num in chunk)
      preview_parts.append(chunk_str)
      last_end = end

    if last_end < total_lines:
      preview_parts.append(f"... (lines {last_end+1}-{total_lines} truncated) ...\n")

    preview_content = "".join(preview_parts)
    return f"File '{os.path.basename(safe_p)}' now has {total_lines} lines. Preview of changed sections:\n```\n{preview_content}```"
  except Exception as e:
    return f"File updated, but failed to generate preview: {str(e)}"


def tool_list_dir(sandbox_dir: str, path: str = ".", max_items: int = 200) -> str:
  """List the contents of a directory path inside the sandbox."""
  try:
    safe_p = get_safe_path(sandbox_dir, path)
    if not os.path.exists(safe_p):
      return f"Error: Path '{path}' does not exist."
    if not os.path.isdir(safe_p):
      return f"Error: Path '{path}' is not a directory."
      
    items = os.listdir(safe_p)
    sorted_items = sorted(items)
    truncated = False
    if len(sorted_items) > max_items:
      sorted_items = sorted_items[:max_items]
      truncated = True
      
    result = []
    for item in sorted_items:
      full_path = os.path.join(safe_p, item)
      rel_path = os.path.relpath(full_path, sandbox_dir)
      if os.path.isdir(full_path):
        result.append(f"[DIR]  {rel_path}/")
      else:
        size = os.path.getsize(full_path)
        result.append(f"[FILE] {rel_path} ({size} bytes)")
    output_str = "\n".join(result) if result else "(Empty directory)"
    if truncated:
      output_str += f"\n\n[WARNING: Directory listing truncated. Showing first {max_items} of {len(items)} items.]"
    return output_str
  except Exception as e:
    return f"Error listing directory: {str(e)}"


def tool_read_file(sandbox_dir: str, path: str, start_line: int = None, end_line: int = None, max_chars: int = 40000, line_numbers: bool = False) -> str:
  """Read the contents of a file inside the sandbox, optionally specifying a 1-indexed line range."""
  try:
    safe_p = get_safe_path(sandbox_dir, path)
    if not os.path.exists(safe_p):
      return f"Error: File '{path}' does not exist."
    if not os.path.isfile(safe_p):
      return f"Error: Path '{path}' is not a file."
      
    with open(safe_p, 'r', encoding='utf-8', errors='replace') as f:
      if start_line is None and end_line is None and not line_numbers:
        content = f.read()
        if len(content) > max_chars:
          return content[:max_chars] + f"\n\n[WARNING: File '{path}' is too large ({len(content)} characters) and has been truncated. Use 'start_line' and 'end_line' parameters to read specific sections.]"
        return content
        
      lines = f.readlines()
      total_lines = len(lines)
      if total_lines == 0:
        return ""

      s = 1 if start_line is None else start_line
      if s < 1 or s > total_lines:
        return f"Error: start_line {start_line} is out of range. The file '{path}' has {total_lines} lines."

      e = total_lines if end_line is None else end_line
      if e < s:
        return f"Error: end_line {end_line} cannot be less than start_line {s}."

      was_clamped = False
      if e > total_lines:
        e = total_lines
        was_clamped = True

      selected_lines = lines[s-1:e]
      if line_numbers:
        content = "".join(f"{s + idx}: {line}" for idx, line in enumerate(selected_lines))
      else:
        content = "".join(selected_lines)

      if was_clamped:
        sep = "\n\n" if not content.endswith("\n") else "\n"
        content += f"{sep}[WARNING: Requested end_line ({end_line}) exceeds total file lines ({total_lines}). Returned lines {s} to {total_lines} (end of file).]"

      if len(content) > max_chars:
        content = content[:max_chars] + f"\n\n[WARNING: File '{path}' section is too large and has been truncated.]"
      return content
  except Exception as e:
    return f"Error reading file: {str(e)}"


def tool_get_file_info(sandbox_dir: str, path: str) -> str:
  """Get metadata info (size, last modified, type, and line count for text files) about a path."""
  try:
    safe_p = get_safe_path(sandbox_dir, path)
    if not os.path.exists(safe_p):
      return f"Error: Path '{path}' does not exist."
      
    stat = os.stat(safe_p)
    is_dir = os.path.isdir(safe_p)
    mtime = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(stat.st_mtime))
    
    info = [
      f"Path: {path}",
      f"Type: {'Directory' if is_dir else 'File'}",
      f"Size: {stat.st_size} bytes",
      f"Last Modified: {mtime}"
    ]
    if not is_dir and is_text_file(safe_p):
      info.append(f"Lines: {count_lines(safe_p)}")
      
    return "\n".join(info)
  except Exception as e:
    return f"Error getting file info: {str(e)}"


def tool_write_file(sandbox_dir: str, path: str, content: str, append: bool = False, session: Optional[Any] = None) -> str:
  """Write text content to a file inside the sandbox."""
  try:
    if session is None:
      session = active_session_var.get()

    safe_p = get_safe_path(sandbox_dir, path, write=True)

    rel_path = os.path.relpath(safe_p, sandbox_dir)
    old_content = ""
    if os.path.exists(safe_p):
      try:
        with open(safe_p, 'r', encoding='utf-8', errors='replace') as f:
          old_content = f.read()
      except Exception:
        pass

    new_content = (old_content + content) if append else content

    diff_shown = False
    if session and hasattr(session, "confirm_file_change"):
      if not getattr(session, "auto_approve", False) and not getattr(session, "headless", False) and old_content != new_content:
        diff_shown = True
      approved, feedback = session.confirm_file_change(rel_path, old_content, new_content)
      if not approved:
        if feedback:
          return f"Change rejected by user with instructions: {feedback}"
        return f"Change rejected by user for file '{rel_path}'."

    backup_file(sandbox_dir, rel_path)
    os.makedirs(os.path.dirname(safe_p), exist_ok=True)
    with open(safe_p, 'a' if append else 'w', encoding='utf-8') as f:
      f.write(content)

    if old_content and not diff_shown:
      print_diff(rel_path, old_content, new_content)

    action = "appended to" if append else "wrote to"
    return f"Successfully {action} file '{rel_path}'."
  except Exception as e:
    return f"Error writing file: {str(e)}"


def parse_aider_patches(patch_text: str) -> List[Tuple[str, str]]:
  """Parses a string containing one or more Aider-style search/replace blocks.

  Format:
  <<<<<<< SEARCH
  old code
  =======
  new code
  >>>>>>> REPLACE
  """
  lines = patch_text.splitlines()
  patches = []
  
  in_search = False
  in_replace = False
  search_lines = []
  replace_lines = []
  search_start_line = 0
  replace_start_line = 0
  
  for idx, line in enumerate(lines):
    line_num = idx + 1
    if line.startswith("<<<<<<< SEARCH"):
      if in_search or in_replace:
        raise ValueError(f"Nested or malformed SEARCH block at line {line_num}")
      in_search = True
      search_start_line = line_num
      search_lines = []
    elif line.startswith("<<<<<<<"):
      raise ValueError(f"Malformed marker at line {line_num}: '{line}'. Expected '<<<<<<< SEARCH'.")
    elif line.startswith("======="):
      if not in_search:
        raise ValueError(f"Unexpected '=======' marker at line {line_num} without an opening '<<<<<<< SEARCH'.")
      in_search = False
      in_replace = True
      replace_start_line = line_num
      replace_lines = []
    elif line.startswith(">>>>>>> REPLACE"):
      if not in_replace:
        raise ValueError(f"Unexpected '>>>>>>> REPLACE' marker at line {line_num} without SEARCH/REPLACE block.")
      in_replace = False
      patches.append(("\n".join(search_lines), "\n".join(replace_lines)))
    elif line.startswith(">>>>>>>"):
      raise ValueError(f"Malformed marker at line {line_num}: '{line}'. Expected '>>>>>>> REPLACE'.")
    else:
      if in_search:
        search_lines.append(line)
      elif in_replace:
        replace_lines.append(line)
        
  if in_search:
    raise ValueError(f"Unclosed SEARCH block starting at line {search_start_line}. Missing '=======' delimiter.")
  if in_replace:
    raise ValueError(f"Unclosed REPLACE block starting at line {replace_start_line}. Missing '>>>>>>> REPLACE' marker.")
    
  return patches


def get_indent_info(line: str) -> Tuple[str, int]:
  """Determines the indentation character and count for a line."""
  indent_chars = ""
  for char in line:
    if char in (' ', '\t'):
      indent_chars += char
    else:
      break
  if '\t' in indent_chars:
    return '\t', indent_chars.count('\t')
  else:
    return ' ', len(indent_chars)


def apply_shift(line: str, shift: int, indent_char: str) -> str:
  """Shifts the indentation of a line by a specified amount."""
  if not line.strip():
    return ""
  if shift == 0:
    return line
  if shift > 0:
    return (indent_char * shift) + line
  else:
    to_remove = abs(shift)
    while to_remove > 0 and line.startswith(indent_char):
      line = line[1:]
      to_remove -= 1
    return line


def compute_shift(file_slice_lines: List[str], search_slice_lines: List[str]) -> Tuple[int, str]:
  """Computes a uniform indentation shift between file lines and search lines.

  Returns (0, " ") if non-empty line counts differ, indent characters conflict,
  or per-line shifts are not uniform across the block.
  """
  f_non_empty = [l for l in file_slice_lines if l.strip()]
  s_non_empty = [l for l in search_slice_lines if l.strip()]
  if not f_non_empty or len(f_non_empty) != len(s_non_empty):
    return 0, " "

  deltas = []
  indent_char = None
  for f_line, s_line in zip(f_non_empty, s_non_empty):
    char_f, count_f = get_indent_info(f_line)
    char_s, count_s = get_indent_info(s_line)
    if count_f > 0 and count_s > 0 and char_f != char_s:
      return 0, " "
    line_char = char_f if count_f > 0 else (char_s if count_s > 0 else " ")
    if count_f > 0 or count_s > 0:
      if indent_char is None:
        indent_char = line_char
      elif indent_char != line_char:
        return 0, " "
    deltas.append(count_f - count_s)

  if len(set(deltas)) != 1:
    return 0, " "
  return deltas[0], indent_char or " "


def _min_indent(lines: List[str], indent_char: str) -> Optional[int]:
  """Returns the minimum leading indent count among non-empty lines, or None."""
  counts = []
  for line in lines:
    if line.strip():
      ch, cnt = get_indent_info(line)
      if cnt > 0 and ch != indent_char:
        return None
      counts.append(cnt)
  return min(counts) if counts else None


def _build_replacement_text(
  content: str,
  start_char: int,
  end_char: int,
  search_block: str,
  replace_block: str,
  shift: int,
  indent_char: str,
  is_subline: bool,
) -> str:
  """Formats the replacement block, applying shift only when safe."""
  has_crlf = "\r\n" in content
  if is_subline:
    if has_crlf:
      return replace_block.replace("\r\n", "\n").replace("\n", "\r\n")
    return replace_block

  replace_lines = replace_block.replace("\r\n", "\n").split("\n")
  effective_shift = shift
  if effective_shift > 0:
    file_slice_lines = content[start_char:end_char].replace("\r\n", "\n").split("\n")
    search_lines = search_block.replace("\r\n", "\n").split("\n")
    min_f = _min_indent(file_slice_lines, indent_char)
    min_s = _min_indent(search_lines, indent_char)
    min_r = _min_indent(replace_lines, indent_char)
    if (
      min_f is not None
      and min_s is not None
      and min_r is not None
      and min_s < min_f
      and min_r >= min_f
    ):
      effective_shift = 0

  if effective_shift != 0:
    shifted_lines = [apply_shift(line, effective_shift, indent_char) for line in replace_lines]
    replace_text = "\n".join(shifted_lines)
  else:
    replace_text = "\n".join(replace_lines)

  if end_char > start_char and content[end_char - 1] in ('\n', '\r'):
    if not replace_text.endswith("\n"):
      replace_text += "\n"

  if has_crlf:
    return replace_text.replace("\n", "\r\n")
  return replace_text


def normalize_code_line(line: str) -> str:
  """Collapses multiple whitespace characters to a single space and strips ends."""
  return re.sub(r'\s+', ' ', line).strip()


def find_block_in_file(file_content: str, search_block: str) -> Tuple[str, Any]:
  """Finds the search block in the file content using cascading exact and fuzzy matching.

  Returns (status, match_info):
  - If found: ("found", (start_char, end_char, shift, indent_char))
  - If not unique: ("not_unique", list_of_matching_line_numbers)
  - If not found: ("not_found", closest_match_dict_or_None)
  - If empty: ("empty_search", None)
  """
  file_content_norm = file_content.replace("\r\n", "\n")
  search_block_norm = search_block.replace("\r\n", "\n")

  file_lines = file_content_norm.split("\n")
  search_lines = search_block_norm.split("\n")

  raw_file_lines_rstripped = [line.rstrip() for line in file_lines]
  raw_search_lines_rstripped = [line.rstrip() for line in search_lines]

  file_lines_rstripped = [re.sub(r'\\+', r'\\', line) for line in raw_file_lines_rstripped]
  search_lines_rstripped = [re.sub(r'\\+', r'\\', line) for line in raw_search_lines_rstripped]

  line_start_chars = []
  curr = 0
  for line in file_lines:
    line_start_chars.append(curr)
    curr += len(line) + 1

  num_file_lines = len(file_lines)
  num_search_lines = len(search_lines)

  if num_search_lines == 0 or (num_search_lines == 1 and search_lines[0] == ""):
    return "empty_search", None

  norm_file_lines = [normalize_code_line(l) for l in file_lines]
  norm_search_lines = [normalize_code_line(l) for l in search_lines]
  file_non_empty = [(idx, norm_file_lines[idx]) for idx in range(num_file_lines) if norm_file_lines[idx]]
  search_non_empty = [(idx, norm_search_lines[idx]) for idx in range(num_search_lines) if norm_search_lines[idx]]
  file_tokens = [tok for _, tok in file_non_empty]
  search_tokens = [tok for _, tok in search_non_empty]

  def get_end_char(end_idx: int) -> int:
    if end_idx >= num_file_lines - 1:
      return len(file_content_norm)
    return line_start_chars[end_idx + 1]

  # --- Tier 1: True Exact Match (modulo trailing whitespace) ---
  exact_matches = []
  for i in range(num_file_lines - num_search_lines + 1):
    if raw_file_lines_rstripped[i:i + num_search_lines] == raw_search_lines_rstripped:
      exact_matches.append(i)

  if len(exact_matches) == 1:
    start_line = exact_matches[0]
    end_line = start_line + num_search_lines - 1
    return "found", (line_start_chars[start_line], get_end_char(end_line), 0, " ")
  elif len(exact_matches) > 1:
    return "not_unique", exact_matches

  # --- Tier 1b: Backslash-Tolerant Exact Match ---
  slash_matches = []
  for i in range(num_file_lines - num_search_lines + 1):
    if file_lines_rstripped[i:i + num_search_lines] == search_lines_rstripped:
      slash_matches.append(i)

  if len(slash_matches) == 1:
    start_line = slash_matches[0]
    end_line = start_line + num_search_lines - 1
    return "found", (line_start_chars[start_line], get_end_char(end_line), 0, " ")
  elif len(slash_matches) > 1:
    return "not_unique", slash_matches

  # --- Tier 2: Normalized Indentation (line-by-line stripped equality) ---
  raw_file_lines_stripped = [line.strip() for line in raw_file_lines_rstripped]
  raw_search_lines_stripped = [line.strip() for line in raw_search_lines_rstripped]

  fuzzy_matches = []
  for i in range(num_file_lines - num_search_lines + 1):
    if raw_file_lines_stripped[i:i + num_search_lines] == raw_search_lines_stripped:
      fuzzy_matches.append(i)

  if len(fuzzy_matches) == 1:
    start_line = fuzzy_matches[0]
    end_line = start_line + num_search_lines - 1
    shift, indent_char = compute_shift(file_lines[start_line:end_line + 1], search_lines)
    return "found", (line_start_chars[start_line], get_end_char(end_line), shift, indent_char)
  elif len(fuzzy_matches) > 1:
    return "not_unique", fuzzy_matches

  # --- Tier 2b: Normalized Indentation with Backslash Tolerance ---
  file_lines_stripped = [line.strip() for line in file_lines_rstripped]
  search_lines_stripped = [line.strip() for line in search_lines_rstripped]

  fuzzy_slash_matches = []
  for i in range(num_file_lines - num_search_lines + 1):
    if file_lines_stripped[i:i + num_search_lines] == search_lines_stripped:
      fuzzy_slash_matches.append(i)

  if len(fuzzy_slash_matches) == 1:
    start_line = fuzzy_slash_matches[0]
    end_line = start_line + num_search_lines - 1
    shift, indent_char = compute_shift(file_lines[start_line:end_line + 1], search_lines)
    return "found", (line_start_chars[start_line], get_end_char(end_line), shift, indent_char)
  elif len(fuzzy_slash_matches) > 1:
    return "not_unique", fuzzy_slash_matches

  fuzzy_matches = []
  for i in range(num_file_lines - num_search_lines + 1):
    if file_lines_stripped[i:i + num_search_lines] == search_lines_stripped:
      fuzzy_matches.append(i)

  if len(fuzzy_matches) == 1:
    start_line = fuzzy_matches[0]
    end_line = start_line + num_search_lines - 1
    shift, indent_char = compute_shift(file_lines[start_line:end_line + 1], search_lines)
    return "found", (line_start_chars[start_line], get_end_char(end_line), shift, indent_char)
  elif len(fuzzy_matches) > 1:
    return "not_unique", fuzzy_matches

  # --- Tier 3: Whitespace & Blank-Line Collapsed Sublist Match ---
  if search_non_empty and file_non_empty:
    tier3_matches = []
    n_tokens = len(search_tokens)
    for j in range(len(file_tokens) - n_tokens + 1):
      if file_tokens[j:j + n_tokens] == search_tokens:
        f_start = file_non_empty[j][0]
        f_end = file_non_empty[j + n_tokens - 1][0]
        # Include leading blank lines if search_lines had them
        s_lead_blanks = 0
        for l in search_lines:
          if not l.strip():
            s_lead_blanks += 1
          else:
            break
        while s_lead_blanks > 0 and f_start > 0 and not file_lines[f_start - 1].strip():
          f_start -= 1
          s_lead_blanks -= 1
        # Include trailing blank lines if search_lines had them
        s_trail_blanks = 0
        for l in reversed(search_lines):
          if not l.strip():
            s_trail_blanks += 1
          else:
            break
        while s_trail_blanks > 0 and f_end < num_file_lines - 1 and not file_lines[f_end + 1].strip():
          f_end += 1
          s_trail_blanks -= 1
        tier3_matches.append((f_start, f_end))

    if len(tier3_matches) == 1:
      start_line, end_line = tier3_matches[0]
      shift, indent_char = compute_shift(file_lines[start_line:end_line + 1], search_lines)
      return "found", (line_start_chars[start_line], get_end_char(end_line), shift, indent_char)
    elif len(tier3_matches) > 1:
      return "not_unique", [m[0] for m in tier3_matches]

  # --- Tier 4: Windowed Fuzzy Match (SequenceMatcher) ---
  candidates = []
  if len(search_non_empty) >= 2 and file_non_empty:
    norm_search = "\n".join(search_tokens)
    M_ne = len(search_tokens)
    num_tokens = len(file_tokens)

    min_w_ne = max(1, M_ne - 3)
    max_w_ne = min(num_tokens, M_ne + 3)

    if num_tokens > 80:
      search_lines_set = set(search_tokens)
      search_tokens_set = set(re.findall(r'\w+|[^\w\s]+', norm_search))

      line_scores = [0] * num_tokens
      for idx, line in enumerate(file_tokens):
        if line in search_lines_set:
          line_scores[idx] = max(len(line), 10)
        else:
          shared = set(re.findall(r'\w+|[^\w\s]+', line)) & search_tokens_set
          if shared:
            line_scores[idx] = sum(len(w) for w in shared)

      pref = [0] * (num_tokens + 1)
      for i, s in enumerate(line_scores):
        pref[i + 1] = pref[i] + s

      max_j_score = 0
      j_scores = []
      for j in range(num_tokens - M_ne + 1):
        sc = pref[j + M_ne] - pref[j]
        if sc > 0:
          if sc > max_j_score:
            max_j_score = sc
          j_scores.append((sc, j))

      cutoff = max(1, int(max_j_score * 0.40)) if max_j_score > 0 else 1
      promising_starts = [j for sc, j in j_scores if sc >= cutoff]
      if len(promising_starts) > 60:
        j_scores.sort(key=lambda x: x[0], reverse=True)
        promising_starts = [j for _, j in j_scores[:60]]
    else:
      promising_starts = list(range(num_tokens))

    if promising_starts:
      sm = difflib.SequenceMatcher(None, '', norm_search)
      for j in promising_starts:
        for W_ne in range(min_w_ne, min(num_tokens - j, max_w_ne) + 1):
          cand_norm = "\n".join(file_tokens[j:j + W_ne])
          sm.set_seq1(cand_norm)
          if sm.quick_ratio() >= 0.70:
            r = sm.ratio()
            if r >= 0.40:
              orig_start = file_non_empty[j][0]
              orig_end = file_non_empty[j + W_ne - 1][0]
              candidates.append((r, orig_start, orig_end))

  if candidates:
    candidates.sort(key=lambda c: c[0], reverse=True)
    best_score, best_start, best_end = candidates[0]

    # Find competing non-overlapping candidates
    competing = []
    for c in candidates:
      score, c_start, c_end = c
      overlap = max(0, min(best_end, c_end) - max(best_start, c_start) + 1)
      if overlap <= 1 and score >= 0.70:
        competing.append(c)

    second_best_score = competing[0][0] if competing else 0.0

    SIMILARITY_THRESHOLD = 0.85
    MARGIN_THRESHOLD = 0.15

    if best_score >= SIMILARITY_THRESHOLD:
      if (best_score - second_best_score) >= MARGIN_THRESHOLD:
        # Include leading blank lines if search_lines had them
        s_lead_blanks = 0
        for l in search_lines:
          if not l.strip():
            s_lead_blanks += 1
          else:
            break
        while s_lead_blanks > 0 and best_start > 0 and not file_lines[best_start - 1].strip():
          best_start -= 1
          s_lead_blanks -= 1
        # Include trailing blank lines if search_lines had them
        s_trail_blanks = 0
        for l in reversed(search_lines):
          if not l.strip():
            s_trail_blanks += 1
          else:
            break
        while s_trail_blanks > 0 and best_end < num_file_lines - 1 and not file_lines[best_end + 1].strip():
          best_end += 1
          s_trail_blanks -= 1

        shift, indent_char = compute_shift(file_lines[best_start:best_end + 1], search_lines)
        return "found", (line_start_chars[best_start], get_end_char(best_end), shift, indent_char, False)
      else:
        return "not_unique", [best_start, competing[0][1]]

  # --- Tier 5: Single-line Substring (Intra-line) Match ---
  if num_search_lines == 1 and search_block_norm:
    occurrences = file_content_norm.count(search_block_norm)
    if occurrences == 1:
      if search_block in file_content:
        start_char = file_content.find(search_block)
        end_char = start_char + len(search_block)
      else:
        start_char = file_content_norm.find(search_block_norm)
        end_char = start_char + len(search_block_norm)
      return "found", (start_char, end_char, 0, " ", True)
    elif occurrences > 1:
      matching_lines = [idx for idx, line in enumerate(file_lines) if search_block_norm in line]
      return "not_unique", matching_lines

  # Failure Diagnostics
  diagnostic_msg = ""

  # Case 1: Multi-line search block divergence
  if num_search_lines > 1:
    best_start = None
    max_matched = 0
    divergence_line = 0
    divergence_expected = ""
    divergence_actual = ""
    s0_stripped = search_lines[0].strip()
    s0_norm = norm_search_lines[0]

    for i, f_line in enumerate(file_lines):
      if s0_stripped and (f_line.strip() == s0_stripped or norm_file_lines[i] == s0_norm):
        matched = 1
        while (i + matched < num_file_lines and
               matched < num_search_lines and
               norm_file_lines[i + matched] == norm_search_lines[matched]):
          matched += 1

        if matched > max_matched and matched < num_search_lines and (i + matched < num_file_lines):
          max_matched = matched
          best_start = i + 1
          divergence_line = i + matched + 1
          divergence_expected = search_lines[matched]
          divergence_actual = file_lines[i + matched]

    if max_matched >= 1 and best_start is not None:
      diagnostic_msg = (
        f"Line {best_start} matched start of SEARCH ({max_matched}/{num_search_lines} line(s) matched), "
        f"but diverged at line {divergence_line}:\n"
        f"  Expected: '{divergence_expected.rstrip()}'\n"
        f"  Actual:   '{divergence_actual.rstrip()}'"
      )

  # Case 2: Multi-line search block text exists as partial substring in the file
  if not diagnostic_msg and num_search_lines > 1:
    if search_block_norm in file_content_norm:
      diagnostic_msg = "SEARCH block text exists in file but spans partial lines. Multi-line SEARCH blocks must match full lines."

  # Case 3: Single-line search block whitespace mismatch
  if not diagnostic_msg and num_search_lines == 1:
    s_clean = norm_search_lines[0]
    if s_clean:
      for i, f_line in enumerate(file_lines):
        if norm_file_lines[i] == s_clean:
          diagnostic_msg = (
            f"Line {i+1} matches SEARCH text but differs in whitespace or indentation:\n"
            f"  File:   '{f_line.rstrip()}'\n"
            f"  SEARCH: '{search_lines[0].rstrip()}'"
          )
          break

  closest_info = None
  if candidates:
    best_c = max(candidates, key=lambda c: c[0])
    if best_c[0] >= 0.40:
      s_l = best_c[1] + 1
      e_l = best_c[2] + 1
      snippet = "".join(f"{s_l + idx}: {file_lines[s_l - 1 + idx]}\n" for idx in range(e_l - s_l + 1))
      closest_info = {
        "start_line": s_l,
        "end_line": e_l,
        "similarity": best_c[0],
        "text": snippet
      }

  if diagnostic_msg:
    if closest_info is None:
      closest_info = {"diagnostic": diagnostic_msg}
    else:
      closest_info["diagnostic"] = diagnostic_msg

  return "not_found", closest_info


def tool_patch_file(sandbox_dir: str, path: str, patch: str, dry_run: bool = False, session: Optional[Any] = None) -> str:
  """Replace one or more unique blocks of text in a file using Aider-style SEARCH/REPLACE blocks."""
  try:
    if session is None:
      session = active_session_var.get()

    safe_p = get_safe_path(sandbox_dir, path, write=True)
    if not os.path.exists(safe_p):
      return f"Error: File '{path}' does not exist. Use write_file to create new files."
    if not os.path.isfile(safe_p):
      return f"Error: Path '{path}' is not a file."

    rel_path = os.path.relpath(safe_p, sandbox_dir)

    try:
      patches = parse_aider_patches(patch)
    except Exception as e:
      return (
        f"Error parsing Aider-style patches: {str(e)}\n"
        "Make sure you use the exact format:\n"
        "<<<<<<< SEARCH\n"
        "...\n"
        "=======\n"
        "...\n"
        ">>>>>>> REPLACE"
      )

    if not patches:
      return "Error: No SEARCH/REPLACE blocks found in the patch parameter."

    with open(safe_p, 'r', encoding='utf-8', errors='replace') as f:
      content = f.read()

    original_content = content

    if dry_run:
      block_reports = []
      has_error = False
      simulated_content = content

      for idx, (search_block, replace_block) in enumerate(patches):
        status, match_info = find_block_in_file(simulated_content, search_block)
        if status == "empty_search":
          has_error = True
          block_reports.append(f"- Block {idx+1}: ERROR - SEARCH block is empty")
        elif status == "not_unique":
          has_error = True
          line_info = ""
          if isinstance(match_info, (list, tuple)) and match_info:
            line_info = f" (matches near line(s): {', '.join(str(m + 1) for m in match_info[:5])})"
          block_reports.append(f"- Block {idx+1}: ERROR - SEARCH block is not unique{line_info}")
        elif status == "not_found":
          has_error = True
          err_detail = "SEARCH block not found"
          if isinstance(match_info, dict):
            if match_info.get("diagnostic"):
              err_detail += f" ({match_info['diagnostic']})"
            elif match_info.get("text"):
              pct = int(match_info["similarity"] * 100)
              err_detail += f" (closest match at lines {match_info['start_line']}-{match_info['end_line']} with {pct}% similarity)"
          block_reports.append(f"- Block {idx+1}: FAILED - {err_detail}")
        elif status == "found":
          start_char, end_char, shift = match_info[:3]
          indent_char = match_info[3] if len(match_info) > 3 else " "
          is_subline = match_info[4] if len(match_info) > 4 else False

          line_num = simulated_content[:start_char].count('\n') + 1
          mode_str = " (sub-line match)" if is_subline else ""
          block_reports.append(f"- Block {idx+1}: WOULD APPLY at line {line_num}{mode_str}")

          replace_block_final = _build_replacement_text(
            simulated_content, start_char, end_char, search_block, replace_block,
            shift, indent_char, is_subline,
          )
          simulated_content = simulated_content[:start_char] + replace_block_final + simulated_content[end_char:]

      if has_error:
        return (
          f"[DRY RUN] Patch validation FAILED for file '{rel_path}'.\n\n"
          f"Per-block status:\n" + "\n".join(block_reports) + "\n\n"
          "No changes were written to disk."
        )

      orig_lines = original_content.splitlines(keepends=True)
      sim_lines = simulated_content.splitlines(keepends=True)
      diff_lines = list(difflib.unified_diff(
        orig_lines,
        sim_lines,
        fromfile=f"a/{rel_path}",
        tofile=f"b/{rel_path}",
        n=3
      ))
      diff_str = "".join(diff_lines) or "(No net changes)\n"
      return (
        f"[DRY RUN] All {len(patches)} patch block(s) would apply successfully to '{rel_path}'.\n\n"
        f"Per-block status:\n" + "\n".join(block_reports) + "\n\n"
        f"Simulated diff:\n```diff\n{diff_str}```\n\n"
        "No changes were written to disk."
      )

    # Real application
    for idx, (search_block, replace_block) in enumerate(patches):
      status, match_info = find_block_in_file(content, search_block)

      if status == "empty_search":
        return f"Error in patch block {idx+1}: SEARCH block is empty."
      elif status == "not_unique":
        line_info = ""
        if isinstance(match_info, (list, tuple)) and match_info:
          line_info = f" (similar matches near line(s): {', '.join(str(m + 1) for m in match_info[:5])})"
        return f"Error in patch block {idx+1}: SEARCH block is not unique. Please provide more context lines.{line_info}"
      elif status == "not_found":
        msg = f"Error in patch block {idx+1}: SEARCH block not found in file. Make sure it matches the file content."
        if isinstance(match_info, dict):
          if match_info.get("diagnostic"):
            msg += f"\nDiagnostic: {match_info['diagnostic']}"
          if match_info.get("text"):
            pct = int(match_info["similarity"] * 100)
            msg += (
              f"\nClosest match found at lines {match_info['start_line']}-{match_info['end_line']} "
              f"(similarity {pct}%):\n```\n{match_info['text']}```\n"
              f"You can use the exact lines above for your SEARCH block."
            )
        return msg

      start_char, end_char, shift = match_info[:3]
      indent_char = match_info[3] if len(match_info) > 3 else " "
      is_subline = match_info[4] if len(match_info) > 4 else False

      replace_block_final = _build_replacement_text(
        content, start_char, end_char, search_block, replace_block,
        shift, indent_char, is_subline,
      )
      content = content[:start_char] + replace_block_final + content[end_char:]

    diff_shown = False
    if not dry_run and session and hasattr(session, "confirm_file_change"):
      if not getattr(session, "auto_approve", False) and not getattr(session, "headless", False) and original_content != content:
        diff_shown = True
      approved, feedback = session.confirm_file_change(rel_path, original_content, content)
      if not approved:
        if feedback:
          return f"Change rejected by user with instructions: {feedback}"
        return f"Change rejected by user for file '{rel_path}'."

    backup_file(sandbox_dir, rel_path)
    with open(safe_p, 'w', encoding='utf-8') as f:
      f.write(content)

    if not diff_shown:
      print_diff(rel_path, original_content, content)

    orig_lines = original_content.splitlines(keepends=True)
    new_lines = content.splitlines(keepends=True)
    diff_lines = list(difflib.unified_diff(
      orig_lines,
      new_lines,
      fromfile=f"a/{rel_path}",
      tofile=f"b/{rel_path}",
      n=3
    ))
    diff_str = "".join(diff_lines) or "(No net changes)\n"
    return f"Successfully updated file '{rel_path}' by applying {len(patches)} patch block(s).\n\n```diff\n{diff_str}```"

  except Exception as e:
    return f"Error patching file: {str(e)}"


def get_available_formatters() -> List[str]:
  """Returns a list of formatting tools currently available on the system path."""
  formatters = []
  for tool in ["black", "ruff", "clang-format", "prettier", "gofmt", "rustfmt", "yapf", "autopep8"]:
    if shutil.which(tool):
      formatters.append(tool)
  return formatters


def _get_format_search_dirs(sandbox_dir: str, file_path: str) -> List[str]:
  """Returns search directories from the file's parent directory up to sandbox_dir."""
  abs_sandbox = os.path.abspath(sandbox_dir)
  abs_file = os.path.abspath(file_path)
  dirs = []
  curr = os.path.dirname(abs_file)
  while True:
    dirs.append(curr)
    if curr == abs_sandbox:
      break
    parent = os.path.dirname(curr)
    if parent == curr:
      break
    curr = parent
  if abs_sandbox not in dirs:
    dirs.append(abs_sandbox)
  return dirs


def _detect_config_for_formatter(formatter: str, search_dirs: List[str]) -> Optional[str]:
  """Detects a configuration file path for a specified formatter."""
  formatter = formatter.lower()
  if formatter == "yapf":
    for d in search_dirs:
      target = os.path.join(d, ".style.yapf")
      if os.path.isfile(target):
        return target
      target = os.path.join(d, "pyproject.toml")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            if "[tool.yapf]" in f.read():
              return target
        except Exception:
          pass
      target = os.path.join(d, "setup.cfg")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            if "[yapf]" in f.read():
              return target
        except Exception:
          pass

  elif formatter == "ruff":
    for d in search_dirs:
      for name in ("ruff.toml", ".ruff.toml"):
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return target
      target = os.path.join(d, "pyproject.toml")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            if "[tool.ruff]" in f.read():
              return target
        except Exception:
          pass

  elif formatter == "black":
    for d in search_dirs:
      target = os.path.join(d, "pyproject.toml")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            if "[tool.black]" in f.read():
              return target
        except Exception:
          pass

  elif formatter == "autopep8":
    for d in search_dirs:
      for name in (".pep8", ".flake8"):
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return target
      target = os.path.join(d, "setup.cfg")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            c = f.read()
            if "[pep8]" in c or "[autopep8]" in c:
              return target
        except Exception:
          pass
      target = os.path.join(d, "pyproject.toml")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            if "[tool.autopep8]" in f.read():
              return target
        except Exception:
          pass

  elif formatter == "clang-format":
    for d in search_dirs:
      for name in (".clang-format", "_clang-format"):
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return target

  elif formatter == "prettier":
    prettier_names = (
      ".prettierrc",
      ".prettierrc.json",
      ".prettierrc.yml",
      ".prettierrc.yaml",
      ".prettierrc.json5",
      ".prettierrc.js",
      ".prettierrc.cjs",
      ".prettierrc.mjs",
      ".prettierrc.toml",
      "prettier.config.js",
      "prettier.config.cjs",
      "prettier.config.mjs"
    )
    for d in search_dirs:
      for name in prettier_names:
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return target
      target = os.path.join(d, "package.json")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            if '"prettier"' in f.read():
              return target
        except Exception:
          pass

  elif formatter == "rustfmt":
    for d in search_dirs:
      for name in ("rustfmt.toml", ".rustfmt.toml"):
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return target

  return None


def _detect_formatter_and_config(ext: str, search_dirs: List[str]) -> Tuple[Optional[str], Optional[str]]:
  """Autodetects formatter and configuration file from repository configs based on file extension."""
  if ext == ".py":
    for d in search_dirs:
      target = os.path.join(d, ".style.yapf")
      if os.path.isfile(target):
        return ("yapf", target)

    for d in search_dirs:
      for name in ("ruff.toml", ".ruff.toml"):
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return ("ruff", target)

    for d in search_dirs:
      target = os.path.join(d, "pyproject.toml")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
          if "[tool.yapf]" in content:
            return ("yapf", target)
          if "[tool.ruff]" in content:
            return ("ruff", target)
          if "[tool.black]" in content:
            return ("black", target)
          if "[tool.autopep8]" in content:
            return ("autopep8", target)
        except Exception:
          pass

    for d in search_dirs:
      target = os.path.join(d, "setup.cfg")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
          if "[yapf]" in content:
            return ("yapf", target)
          if "[pep8]" in content or "[autopep8]" in content:
            return ("autopep8", target)
        except Exception:
          pass

    for d in search_dirs:
      for name in (".pep8", ".flake8"):
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return ("autopep8", target)

  elif ext in (".c", ".cpp", ".h", ".hpp", ".cs", ".java", ".sv", ".svh", ".v"):
    for d in search_dirs:
      for name in (".clang-format", "_clang-format"):
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return ("clang-format", target)

  elif ext in (".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".md", ".json", ".yaml", ".yml"):
    prettier_names = (
      ".prettierrc",
      ".prettierrc.json",
      ".prettierrc.yml",
      ".prettierrc.yaml",
      ".prettierrc.json5",
      ".prettierrc.js",
      ".prettierrc.cjs",
      ".prettierrc.mjs",
      ".prettierrc.toml",
      "prettier.config.js",
      "prettier.config.cjs",
      "prettier.config.mjs"
    )
    for d in search_dirs:
      for name in prettier_names:
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return ("prettier", target)
      target = os.path.join(d, "package.json")
      if os.path.isfile(target):
        try:
          with open(target, "r", encoding="utf-8", errors="ignore") as f:
            if '"prettier"' in f.read():
              return ("prettier", target)
        except Exception:
          pass

  elif ext in (".rs", ".rlib"):
    for d in search_dirs:
      for name in ("rustfmt.toml", ".rustfmt.toml"):
        target = os.path.join(d, name)
        if os.path.isfile(target):
          return ("rustfmt", target)

  return (None, None)


def _is_tool_available(tool: str, session: Any = None) -> bool:
  backend = getattr(session, "backend", None)
  if backend and getattr(backend, "get_name", lambda: "")() == "docker":
    try:
      backend.ensure_running()
      res = subprocess.run(
        [backend.docker_bin, "exec", backend.container_name, "which", tool],
        capture_output=True,
        text=True,
        env=backend._get_docker_env() if hasattr(backend, "_get_docker_env") else None
      )
      return res.returncode == 0
    except Exception:
      pass
  return shutil.which(tool) is not None


def _run_formatter_cmd(cmd_list: List[str], sandbox_dir: str, session: Any = None) -> Tuple[int, str, str]:
  record_command_binaries(cmd_list, session)
  cmd_str = " ".join(shlex.quote(arg) for arg in cmd_list)
  backend = getattr(session, "backend", None)
  if backend:
    cmd_args, use_shell, cwd = backend.build_command_args(cmd_str, cwd=sandbox_dir)
    env = backend._get_docker_env() if hasattr(backend, "_get_docker_env") else None
    res = subprocess.run(cmd_args, capture_output=True, text=True, shell=use_shell, cwd=cwd, env=env)
    return res.returncode, res.stdout, res.stderr
  elif session and getattr(session, "landlock_bin", None) and sandbox_dir:
    from chatty.landlock import wrap_command_with_landlock
    rw_whitelist = list(session.allowed_rw_paths) + list(session.temp_allowed_rw_paths)
    landlock_args = wrap_command_with_landlock(session.landlock_bin, sandbox_dir, cmd_str, rw_paths=rw_whitelist)
    res = subprocess.run(landlock_args, capture_output=True, text=True, cwd=sandbox_dir)
    return res.returncode, res.stdout, res.stderr
  else:
    res = subprocess.run(cmd_list, capture_output=True, text=True, cwd=sandbox_dir)
    return res.returncode, res.stdout, res.stderr


ALL_SUPPORTED_FORMAT_EXTENSIONS = {
  ".py",
  ".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".hxx", ".cs", ".java", ".sv", ".svh", ".v",
  ".go",
  ".rs", ".rlib",
  ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".md", ".json", ".yaml", ".yml",
}

FORMATTER_COMPATIBLE_EXTENSIONS = {
  "black": {".py"},
  "ruff": {".py"},
  "yapf": {".py"},
  "autopep8": {".py"},
  "clang-format": {".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".hxx", ".cs", ".java", ".sv", ".svh", ".v"},
  "gofmt": {".go"},
  "rustfmt": {".rs", ".rlib"},
  "prettier": {".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".md", ".json", ".yaml", ".yml"},
  "built-in-json": {".json"},
  "built-in-yaml": {".yaml", ".yml"},
  "built-in": {".json", ".yaml", ".yml"},
}


def _format_single_file_impl(
  sandbox_dir: str,
  safe_p: str,
  formatter: Optional[str] = None,
  config_path: Optional[str] = None,
  session: Any = None
) -> Tuple[str, str, Optional[str]]:
  """Formats a single file.

  Returns (status, message, formatter_used).
  status is one of: 'formatted', 'unchanged', 'skipped', 'error'
  """
  try:
    rel_path = os.path.relpath(safe_p, sandbox_dir)
    ext = os.path.splitext(safe_p)[1].lower()

    # 1. Resolve custom configuration file path if specified
    config_abs_path = None
    if config_path:
      config_abs_path = get_safe_path(sandbox_dir, config_path)
      if not os.path.exists(config_abs_path):
        return ("error", f"Error: Configuration file '{config_path}' does not exist.", None)

    with open(safe_p, 'r', encoding='utf-8', errors='replace') as f:
      old_content = f.read()

    # 2. Determine which formatter to use
    chosen_formatter = None
    search_dirs = _get_format_search_dirs(sandbox_dir, safe_p)

    if formatter:
      formatter_lower = formatter.lower()
      if not _is_tool_available(formatter_lower, session):
        if formatter_lower in ("built-in-json", "built-in-yaml", "built-in"):
          chosen_formatter = formatter_lower
        else:
          return ("error", f"Error: Formatter '{formatter}' is not installed or not found in system path.", None)
      else:
        chosen_formatter = formatter_lower

      if not config_abs_path:
        config_abs_path = _detect_config_for_formatter(chosen_formatter, search_dirs)

    else:
      # Auto-detect formatter and configuration file from repository configs
      detected_formatter, detected_config = _detect_formatter_and_config(ext, search_dirs)
      if detected_formatter:
        if not _is_tool_available(detected_formatter, session):
          rel_cfg = os.path.relpath(detected_config, sandbox_dir) if detected_config else "repo config"
          return ("error", f"Error: Formatter '{detected_formatter}' detected from configuration file '{rel_cfg}' is not installed on the system.", None)
        chosen_formatter = detected_formatter
        if not config_abs_path:
          config_abs_path = detected_config
      else:
        # Fall back to auto-select based on file extension
        if ext == ".py":
          for tool in ["black", "ruff", "yapf", "autopep8"]:
            if _is_tool_available(tool, session):
              chosen_formatter = tool
              break
          if not chosen_formatter:
            return ("error", "Error: No Python formatter found (black, ruff, yapf, or autopep8).", None)
        elif ext in (".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".hxx", ".cs", ".java", ".sv", ".svh", ".v"):
          if _is_tool_available("clang-format", session):
            chosen_formatter = "clang-format"
          else:
            return ("error", "Error: clang-format is not installed on the system.", None)
        elif ext == ".go":
          if _is_tool_available("gofmt", session):
            chosen_formatter = "gofmt"
          else:
            return ("error", "Error: gofmt is not installed on the system.", None)
        elif ext in (".rs", ".rlib"):
          if _is_tool_available("rustfmt", session):
            chosen_formatter = "rustfmt"
          else:
            return ("error", "Error: rustfmt is not installed on the system.", None)
        elif ext in (".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".md", ".json", ".yaml", ".yml"):
          if _is_tool_available("prettier", session):
            chosen_formatter = "prettier"
          elif ext == ".json":
            chosen_formatter = "built-in-json"
          elif ext in (".yaml", ".yml"):
            chosen_formatter = "built-in-yaml"
          else:
            return ("error", "Error: prettier is not installed on the system.", None)
        else:
          return ("error", f"Error: No formatter configured for files with extension '{ext}'.", None)

    backup_file(sandbox_dir, rel_path)

    # 3. Run the chosen formatter command
    formatted_content = None
    formatter_used = chosen_formatter
    target_rel = os.path.relpath(safe_p, sandbox_dir)
    config_rel = os.path.relpath(config_abs_path, sandbox_dir) if config_abs_path else None

    if chosen_formatter == "black":
      cmd_args = ["black", "-q"]
      if config_rel:
        cmd_args.extend(["--config", config_rel])
      cmd_args.append(target_rel)
      retcode, stdout, stderr = _run_formatter_cmd(cmd_args, sandbox_dir, session)
      if retcode != 0:
        err_msg = stderr.strip() or stdout.strip() or f"exit code {retcode}"
        return ("error", f"Error running {chosen_formatter}: {err_msg}", chosen_formatter)

    elif chosen_formatter == "ruff":
      cmd_args = ["ruff", "format"]
      if config_rel:
        cmd_args.extend(["--config", config_rel])
      cmd_args.append(target_rel)
      retcode, stdout, stderr = _run_formatter_cmd(cmd_args, sandbox_dir, session)
      if retcode != 0:
        err_msg = stderr.strip() or stdout.strip() or f"exit code {retcode}"
        return ("error", f"Error running {chosen_formatter}: {err_msg}", chosen_formatter)

    elif chosen_formatter == "clang-format":
      cmd_args = ["clang-format", "-i"]
      if config_rel:
        cmd_args.append(f"-style=file:{config_rel}")
      cmd_args.append(target_rel)
      retcode, stdout, stderr = _run_formatter_cmd(cmd_args, sandbox_dir, session)
      if retcode != 0:
        err_msg = stderr.strip() or stdout.strip() or f"exit code {retcode}"
        return ("error", f"Error running {chosen_formatter}: {err_msg}", chosen_formatter)

    elif chosen_formatter == "prettier":
      cmd_args = ["prettier", "--write"]
      if config_rel:
        cmd_args.extend(["--config", config_rel])
      cmd_args.append(target_rel)
      retcode, stdout, stderr = _run_formatter_cmd(cmd_args, sandbox_dir, session)
      if retcode != 0:
        err_msg = stderr.strip() or stdout.strip() or f"exit code {retcode}"
        return ("error", f"Error running {chosen_formatter}: {err_msg}", chosen_formatter)

    elif chosen_formatter == "gofmt":
      cmd_args = ["gofmt", "-w", target_rel]
      retcode, stdout, stderr = _run_formatter_cmd(cmd_args, sandbox_dir, session)
      if retcode != 0:
        err_msg = stderr.strip() or stdout.strip() or f"exit code {retcode}"
        return ("error", f"Error running {chosen_formatter}: {err_msg}", chosen_formatter)

    elif chosen_formatter == "rustfmt":
      cmd_args = ["rustfmt"]
      if config_rel:
        cmd_args.extend(["--config-path", config_rel])
      cmd_args.append(target_rel)
      retcode, stdout, stderr = _run_formatter_cmd(cmd_args, sandbox_dir, session)
      if retcode != 0:
        err_msg = stderr.strip() or stdout.strip() or f"exit code {retcode}"
        return ("error", f"Error running {chosen_formatter}: {err_msg}", chosen_formatter)

    elif chosen_formatter == "yapf":
      cmd_args = ["yapf", "-i"]
      if config_rel:
        cmd_args.extend(["--style", config_rel])
      cmd_args.append(target_rel)
      retcode, stdout, stderr = _run_formatter_cmd(cmd_args, sandbox_dir, session)
      if retcode != 0:
        err_msg = stderr.strip() or stdout.strip() or f"exit code {retcode}"
        return ("error", f"Error running {chosen_formatter}: {err_msg}", chosen_formatter)

    elif chosen_formatter == "autopep8":
      cmd_args = ["autopep8", "-i"]
      if config_rel:
        cmd_args.extend(["--global-config", config_rel])
      cmd_args.append(target_rel)
      retcode, stdout, stderr = _run_formatter_cmd(cmd_args, sandbox_dir, session)
      if retcode != 0:
        err_msg = stderr.strip() or stdout.strip() or f"exit code {retcode}"
        return ("error", f"Error running {chosen_formatter}: {err_msg}", chosen_formatter)

    elif chosen_formatter in ("built-in-json", "built-in"):
      try:
        data = json.loads(old_content)
        formatted_content = json.dumps(data, indent=2) + "\n"
        formatter_used = "built-in JSON formatter"
      except json.JSONDecodeError as e:
        return ("error", f"Error parsing JSON: {str(e)}", "built-in JSON formatter")

    elif chosen_formatter in ("built-in-yaml", "built-in"):
      import yaml
      try:
        data = yaml.safe_load(old_content)
        formatted_content = yaml.safe_dump(data, default_flow_style=False, sort_keys=False)
        formatter_used = "built-in PyYAML formatter"
      except Exception as e:
        return ("error", f"Error formatting YAML: {str(e)}", "built-in PyYAML formatter")

    else:
      return ("error", f"Error: Unsupported formatter '{chosen_formatter}'.", None)

    # 4. Save and return results
    if formatted_content is not None and formatted_content != old_content:
      with open(safe_p, 'w', encoding='utf-8') as f:
        f.write(formatted_content)

    if formatted_content is None:
      with open(safe_p, 'r', encoding='utf-8', errors='replace') as f:
        formatted_content = f.read()

    if formatted_content == old_content:
      return ("unchanged", f"File '{rel_path}' is already formatted correctly.", formatter_used)

    print_diff(rel_path, old_content, formatted_content)
    config_info = f" (config: {os.path.relpath(config_abs_path, sandbox_dir)})" if config_abs_path else ""
    return ("formatted", f"Successfully formatted file '{rel_path}' using {formatter_used}{config_info}.", formatter_used)

  except Exception as e:
    return ("error", f"Error formatting file: {str(e)}", None)


def _collect_format_targets(
  sandbox_dir: str,
  targets: List[str]
) -> Tuple[List[str], List[str]]:
  """Expands targets (files, directories, glob patterns) into relative file paths.

  Returns (matched_relative_files, missing_targets).
  """
  ignore_patterns = load_ignore_patterns(sandbox_dir)
  matched_files: List[str] = []
  missing_targets: List[str] = []

  for raw_target in targets:
    target = raw_target.strip()
    if not target:
      continue

    has_wildcard = any(c in target for c in ('*', '?', '['))
    if has_wildcard:
      if os.path.isabs(target):
        try:
          rel_pat = os.path.relpath(target, sandbox_dir)
          if rel_pat.startswith(".."):
            missing_targets.append(target)
            continue
        except Exception:
          missing_targets.append(target)
          continue
      else:
        rel_pat = os.path.normpath(target)
        if rel_pat.startswith(".."):
          missing_targets.append(target)
          continue

      found_matches = glob.glob(rel_pat, root_dir=sandbox_dir, recursive=True)
      if not found_matches and "/" not in rel_pat and not rel_pat.startswith("**"):
        recursive_pat = os.path.join("**", rel_pat)
        found_matches = glob.glob(recursive_pat, root_dir=sandbox_dir, recursive=True)

      matched_in_pattern = 0
      for m in found_matches:
        norm_m = os.path.normpath(m)
        if is_path_ignored(norm_m, ignore_patterns):
          continue
        abs_m = os.path.join(sandbox_dir, norm_m)
        if os.path.isfile(abs_m):
          matched_files.append(norm_m)
          matched_in_pattern += 1

      if matched_in_pattern == 0:
        missing_targets.append(target)

    else:
      try:
        safe_p = get_safe_path(sandbox_dir, target, write=True)
      except Exception:
        missing_targets.append(target)
        continue

      if not os.path.exists(safe_p):
        missing_targets.append(target)
        continue

      if os.path.isdir(safe_p):
        dir_matched = 0
        for root, dirs, files in os.walk(safe_p):
          for d in list(dirs):
            dir_path = os.path.join(root, d)
            try:
              safe_dir = get_safe_path(sandbox_dir, dir_path, prompt=False)
              rel_dir = os.path.relpath(safe_dir, sandbox_dir)
              if is_path_ignored(rel_dir, ignore_patterns, is_dir=True):
                dirs.remove(d)
            except Exception:
              dirs.remove(d)
          for file in files:
            full_path = os.path.join(root, file)
            try:
              safe_file_path = get_safe_path(sandbox_dir, full_path, prompt=False)
              rel_path = os.path.relpath(safe_file_path, sandbox_dir)
              if is_path_ignored(rel_path, ignore_patterns):
                continue
              if os.path.isfile(safe_file_path):
                matched_files.append(rel_path)
                dir_matched += 1
            except Exception:
              continue

        if dir_matched == 0:
          missing_targets.append(target)

      elif os.path.isfile(safe_p):
        rel_p = os.path.relpath(safe_p, sandbox_dir)
        matched_files.append(rel_p)

  seen = set()
  deduped: List[str] = []
  for f in matched_files:
    if f not in seen:
      seen.add(f)
      deduped.append(f)

  deduped.sort()
  return (deduped, missing_targets)


def tool_format_file(
  sandbox_dir: str,
  path: Optional[Union[str, Sequence[str]]] = None,
  formatter: Optional[str] = None,
  config_path: Optional[str] = None,
  session: Any = None,
  paths: Optional[Union[str, Sequence[str]]] = None
) -> str:
  """Automatically format source code files using the appropriate formatter."""
  try:
    raw_targets: List[str] = []
    if isinstance(path, str):
      raw_targets.append(path)
    elif isinstance(path, (list, tuple, set)):
      for p in path:
        if p:
          raw_targets.append(str(p))

    if isinstance(paths, str):
      raw_targets.append(paths)
    elif isinstance(paths, (list, tuple, set)):
      for p in paths:
        if p:
          raw_targets.append(str(p))

    if not raw_targets:
      return "Error: Missing parameter 'path' or 'paths'."

    is_batch = (
      paths is not None
      or isinstance(path, (list, tuple, set))
      or len(raw_targets) > 1
      or any(any(c in t for c in ('*', '?', '[')) for t in raw_targets)
    )

    if not is_batch:
      target = raw_targets[0]
      safe_p = get_safe_path(sandbox_dir, target, write=True)
      if not os.path.exists(safe_p):
        return f"Error: File '{target}' does not exist."
      if os.path.isdir(safe_p):
        is_batch = True
      else:
        if not os.path.isfile(safe_p):
          return f"Error: Path '{target}' is not a file."

        status, message, _ = _format_single_file_impl(
          sandbox_dir,
          safe_p,
          formatter=formatter,
          config_path=config_path,
          session=session
        )
        return message

    matched_files, missing_targets = _collect_format_targets(sandbox_dir, raw_targets)

    if not matched_files:
      if missing_targets:
        return f"Error: Target path(s) or pattern(s) not found: {', '.join(missing_targets)}"
      return f"No matching files found for pattern(s): {', '.join(raw_targets)}"

    formatted_files: List[Tuple[str, str]] = []
    unchanged_files: List[str] = []
    skipped_files: List[Tuple[str, str]] = []
    error_files: List[Tuple[str, str]] = []

    for rel_path in matched_files:
      abs_file = get_safe_path(sandbox_dir, rel_path, write=True)
      ext = os.path.splitext(abs_file)[1].lower()

      if formatter:
        f_lower = formatter.lower()
        if f_lower in FORMATTER_COMPATIBLE_EXTENSIONS and ext not in FORMATTER_COMPATIBLE_EXTENSIONS[f_lower]:
          skipped_files.append((rel_path, f"not supported by formatter '{formatter}'"))
          continue
      else:
        if ext not in ALL_SUPPORTED_FORMAT_EXTENSIONS:
          skipped_files.append((rel_path, f"no formatter configured for extension '{ext}'"))
          continue

      status, msg, f_used = _format_single_file_impl(
        sandbox_dir,
        abs_file,
        formatter=formatter,
        config_path=config_path,
        session=session
      )
      if status == "formatted":
        formatted_files.append((rel_path, f_used or "formatter"))
      elif status == "unchanged":
        unchanged_files.append(rel_path)
      elif status == "skipped":
        skipped_files.append((rel_path, msg))
      else:
        error_files.append((rel_path, msg))

    total_count = len(formatted_files) + len(unchanged_files) + len(error_files)
    if total_count == 0 and skipped_files:
      return f"No formattable files found ({len(skipped_files)} file(s) skipped)."

    if len(formatted_files) == 0 and len(error_files) == 0:
      return f"All {len(unchanged_files)} file(s) are already formatted correctly."

    summary_lines = []
    detail_counts = []
    if unchanged_files:
      detail_counts.append(f"{len(unchanged_files)} unchanged")
    if error_files:
      detail_counts.append(f"{len(error_files)} error(s)")
    if skipped_files:
      detail_counts.append(f"{len(skipped_files)} skipped")

    header_base = f"Formatted {len(formatted_files)} of {total_count} file(s)"
    if detail_counts:
      summary_lines.append(f"{header_base} ({', '.join(detail_counts)}):")
    else:
      summary_lines.append(f"{header_base}:")

    for f_path, f_used in formatted_files:
      summary_lines.append(f"  - formatted: {f_path} ({f_used})")

    for f_path, err_msg in error_files:
      summary_lines.append(f"  - error: {f_path}: {err_msg}")

    if len(unchanged_files) <= 10:
      for f_path in unchanged_files:
        summary_lines.append(f"  - unchanged: {f_path}")
    elif unchanged_files:
      summary_lines.append(f"  - unchanged: {len(unchanged_files)} file(s)")

    return "\n".join(summary_lines)

  except Exception as e:
    return f"Error formatting files: {str(e)}"


def tool_move_file(sandbox_dir: str, src: str, dest: str) -> str:
  """Move or rename a file or directory inside the sandbox."""
  try:
    safe_src = get_safe_path(sandbox_dir, src, write=True)
    safe_dest = get_safe_path(sandbox_dir, dest, write=True)
    
    if not os.path.exists(safe_src):
      return f"Error: Source path '{src}' does not exist."
      
    if os.path.exists(safe_dest) and os.path.isfile(safe_dest):
      backup_file(sandbox_dir, os.path.relpath(safe_dest, sandbox_dir))
    if os.path.isfile(safe_src):
      backup_file(sandbox_dir, os.path.relpath(safe_src, sandbox_dir))
      
    dest_parent = os.path.dirname(safe_dest)
    if not os.path.exists(dest_parent):
      os.makedirs(dest_parent, exist_ok=True)
      
    shutil.move(safe_src, safe_dest)
    
    rel_src = os.path.relpath(safe_src, sandbox_dir)
    rel_dest = os.path.relpath(safe_dest, sandbox_dir)
    return f"Successfully moved '{rel_src}' to '{rel_dest}'."
  except Exception as e:
    return f"Error moving file/directory: {str(e)}"


def tool_copy_file(sandbox_dir: str, src: str, dest: str) -> str:
  """Copy a file or directory inside the sandbox."""
  try:
    safe_src = get_safe_path(sandbox_dir, src, write=False)
    safe_dest = get_safe_path(sandbox_dir, dest, write=True)
    
    if not os.path.exists(safe_src):
      return f"Error: Source path '{src}' does not exist."
      
    if os.path.exists(safe_dest) and os.path.isfile(safe_dest):
      backup_file(sandbox_dir, os.path.relpath(safe_dest, sandbox_dir))
      
    dest_parent = os.path.dirname(safe_dest)
    if not os.path.exists(dest_parent):
      os.makedirs(dest_parent, exist_ok=True)
      
    if os.path.isdir(safe_src):
      shutil.copytree(safe_src, safe_dest, dirs_exist_ok=True)
    else:
      shutil.copy2(safe_src, safe_dest)
      
    rel_src = os.path.relpath(safe_src, sandbox_dir)
    rel_dest = os.path.relpath(safe_dest, sandbox_dir)
    return f"Successfully copied '{rel_src}' to '{rel_dest}'."
  except Exception as e:
    return f"Error copying file/directory: {str(e)}"

def tool_delete_file(sandbox_dir: str, path: Union[str, List[str]]) -> str:
  """Delete a file or multiple files inside the sandbox. Fails if a path is a directory."""
  if isinstance(path, list):
    if not path:
      return "Error: No paths provided."
    results = []
    for p in path:
      if not isinstance(p, str):
        results.append(f"Error: Invalid path type: {type(p).__name__}")
        continue
      results.append(tool_delete_file(sandbox_dir, p))
    return "\n".join(results)

  try:
    safe_path = get_safe_path(sandbox_dir, path, write=True)
    
    if not os.path.exists(safe_path):
      return f"Error: Path '{path}' does not exist."
      
    if os.path.isdir(safe_path):
      return f"Error: Path '{path}' is a directory. Use 'delete_directory' instead."
      
    rel_path = os.path.relpath(safe_path, sandbox_dir)
    backup_file(sandbox_dir, rel_path)
    os.remove(safe_path)
    return f"Successfully deleted file '{rel_path}'."
  except Exception as e:
    return f"Error deleting file: {str(e)}"


def tool_delete_directory(sandbox_dir: str, path: Union[str, List[str]], recursive: bool = False) -> str:
  """Delete a directory or multiple directories inside the sandbox."""
  if isinstance(path, list):
    if not path:
      return "Error: No paths provided."
    results = []
    for p in path:
      if not isinstance(p, str):
        results.append(f"Error: Invalid path type: {type(p).__name__}")
        continue
      results.append(tool_delete_directory(sandbox_dir, p, recursive=recursive))
    return "\n".join(results)

  try:
    safe_path = get_safe_path(sandbox_dir, path, write=True)
    
    if not os.path.exists(safe_path):
      return f"Error: Path '{path}' does not exist."
      
    if not os.path.isdir(safe_path):
      return f"Error: Path '{path}' is a file. Use 'delete_file' instead."
      
    rel_path = os.path.relpath(safe_path, sandbox_dir)
    
    if not recursive:
      try:
        contents = os.listdir(safe_path)
        if contents:
          return f"Error: Directory '{rel_path}' is not empty. Set recursive=True to delete it and all its contents."
      except Exception:
        pass
        
    if recursive:
      for root, _, files in os.walk(safe_path):
        for file in files:
          abs_f = os.path.join(root, file)
          rel_f = os.path.relpath(abs_f, sandbox_dir)
          backup_file(sandbox_dir, rel_f)
      shutil.rmtree(safe_path)
    else:
      os.rmdir(safe_path)
    return f"Successfully deleted directory '{rel_path}'."
  except Exception as e:
    return f"Error deleting directory: {str(e)}"


def tool_make_directory(sandbox_dir: str, path: Union[str, List[str]]) -> str:
  """Create a new directory or multiple directories (and any parent directories) inside the sandbox."""
  if isinstance(path, list):
    if not path:
      return "Error: No paths provided."
    results = []
    for p in path:
      if not isinstance(p, str):
        results.append(f"Error: Invalid path type: {type(p).__name__}")
        continue
      results.append(tool_make_directory(sandbox_dir, p))
    return "\n".join(results)

  try:
    safe_path = get_safe_path(sandbox_dir, path, write=True)
    
    if os.path.exists(safe_path):
      if os.path.isdir(safe_path):
        return f"Directory '{path}' already exists."
      else:
        return f"Error: Path '{path}' already exists but is a file."
        
    os.makedirs(safe_path, exist_ok=True)
    rel_path = os.path.relpath(safe_path, sandbox_dir)
    return f"Successfully created directory '{rel_path}'."
  except Exception as e:
    return f"Error creating directory: {str(e)}"


def tool_hex_dump(
    sandbox_dir: str,
    path: str,
    start_offset: int = 0,
    size: int = 256,
    format: str = "canonical",
    word_size: int = 8,
    endian: str = "little",
    signed: bool = False
) -> str:
  """Inspect a binary file by dumping its content as formatted hex/integers."""
  try:
    safe_p = get_safe_path(sandbox_dir, path)
    if not os.path.exists(safe_p):
      return f"Error: File '{path}' does not exist."
    if not os.path.isfile(safe_p):
      return f"Error: Path '{path}' is not a file."
      
    file_size = os.path.getsize(safe_p)
    if start_offset < 0 or start_offset >= file_size:
      if file_size == 0 and start_offset == 0:
        return f"File '{path}' is empty (0 bytes)."
      return f"Error: start_offset {start_offset} is out of range. File '{path}' is {file_size} bytes."
      
    if size <= 0:
      return "Error: size must be greater than 0."
    
    # Cap size to prevent huge dumps (e.g. max 16KB)
    max_dump_bytes = 16384
    if size > max_dump_bytes:
      size = max_dump_bytes
      truncated_msg = f"\n\n[WARNING: Hex dump size truncated to max limit of {max_dump_bytes} bytes.]"
    else:
      truncated_msg = ""
      
    with open(safe_p, "rb") as f:
      f.seek(start_offset)
      data = f.read(size)
      
    if not data:
      return f"No bytes read from file '{path}' at offset {start_offset}."
      
    # Validate word size
    word_bytes = word_size // 8
    if word_bytes not in (1, 2, 4, 8) or word_size % 8 != 0:
      return f"Error: Unsupported word_size {word_size}-bit. Must be 8, 16, 32, or 64."
      
    if endian not in ("little", "big"):
      return f"Error: Unsupported endianness '{endian}'. Must be 'little' or 'big'."
      
    # Validate format parameter
    valid_formats = ("canonical", "hex", "dec", "int", "raw")
    if format not in valid_formats:
      return f"Error: Unsupported format '{format}'. Supported formats: {', '.join(valid_formats)}."

    # If raw format is requested, return simple hex of raw bytes (only makes sense for 8-bit/byte level)
    if format == "raw":
      if word_size != 8:
        return "Error: format 'raw' is only supported with word_size=8."
      return data.hex() + truncated_msg

    # Handling canonical 8-bit layout (hexdump -C layout)
    if word_size == 8 and format == "canonical":
      lines = []
      for i in range(0, len(data), 16):
        chunk = data[i:i+16]
        addr = start_offset + i
        h1 = " ".join(f"{b:02x}" for b in chunk[:8])
        h2 = " ".join(f"{b:02x}" for b in chunk[8:])
        hex_str = f"{h1:<23}  {h2:<23}"
        ascii_str = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{addr:08x}  {hex_str}  |{ascii_str}|")
      return "\n".join(lines) + truncated_msg

    # Otherwise, parse bytes into integers of requested word size
    num_words = len(data) // word_bytes
    leftover = len(data) % word_bytes
    
    chunks = [data[i * word_bytes : (i + 1) * word_bytes] for i in range(num_words)]
    values = [int.from_bytes(chunk, byteorder=endian, signed=signed) for chunk in chunks]
    
    leftover_msg = ""
    if leftover > 0:
      leftover_msg = f"\n\n[WARNING: Ignored {leftover} trailing byte(s) because they do not fit into the {word_size}-bit word size.]"

    lines = []
    for i, val in enumerate(values):
      addr = start_offset + i * word_bytes
      
      if format == "canonical":
        # Formatted details including address, hex representation, and decimal value
        if word_size == 16:
          lines.append(f"{addr:08x}  0x{val:04x}  ({val})")
        elif word_size == 32:
          lines.append(f"{addr:08x}  0x{val:08x}  ({val})")
        elif word_size == 64:
          lines.append(f"{addr:08x}  0x{val:016x}  ({val})")
        else: # word_size == 8 (non-canonical hex list with dec)
          lines.append(f"{addr:08x}  0x{val:02x}  ({val})")
          
      elif format == "hex":
        if word_size == 8:
          lines.append(f"{addr:08x}: 0x{val:02x}")
        elif word_size == 16:
          lines.append(f"{addr:08x}: 0x{val:04x}")
        elif word_size == 32:
          lines.append(f"{addr:08x}: 0x{val:08x}")
        elif word_size == 64:
          lines.append(f"{addr:08x}: 0x{val:016x}")
          
      elif format in ("dec", "int"):
        lines.append(f"{addr:08x}: {val}")

    return "\n".join(lines) + truncated_msg + leftover_msg
  except Exception as e:
    return f"Error performing hex dump: {str(e)}"


def tool_list_file_backups(sandbox_dir: str, path: str) -> str:
  """Lists all backups for the given path."""
  try:
    safe_p = get_safe_path(sandbox_dir, path)
    rel_path = os.path.relpath(safe_p, sandbox_dir)
    
    from chatty.backup import list_backups
    backups = list_backups(sandbox_dir, rel_path)
    if not backups:
      return f"No backups found for file '{rel_path}'."
      
    lines = [f"Backups for file '{rel_path}' (newest first):"]
    for idx, (ts, time_str) in enumerate(backups, 1):
      lines.append(f"  {idx}. Timestamp: {ts} | Time: {time_str}")
    return "\n".join(lines)
  except Exception as e:
    return f"Error listing backups: {str(e)}"


def tool_read_file_backup(
    sandbox_dir: str,
    path: str,
    timestamp: int,
    start_line: int = None,
    end_line: int = None,
    max_chars: int = 40000,
    line_numbers: bool = False
) -> str:
  """Reads the contents of a specific backup file for path and timestamp."""
  try:
    safe_p = get_safe_path(sandbox_dir, path)
    rel_path = os.path.relpath(safe_p, sandbox_dir)

    from chatty.backup import get_file_backups_dir
    backup_file_path = os.path.join(get_file_backups_dir(sandbox_dir, rel_path), f"{timestamp}.bak")
    
    if not os.path.exists(backup_file_path):
      return f"Error: Backup with timestamp '{timestamp}' for '{rel_path}' does not exist."
      
    if not os.path.isfile(backup_file_path):
      return f"Error: Backup path is not a file."
      
    with open(backup_file_path, 'r', encoding='utf-8', errors='replace') as f:
      if start_line is None and end_line is None and not line_numbers:
        content = f.read()
        if len(content) > max_chars:
          return content[:max_chars] + f"\n\n[WARNING: Backup file is too large ({len(content)} characters) and has been truncated. Use 'start_line' and 'end_line' parameters to read specific sections.]"
        return content
        
      lines = f.readlines()
      total_lines = len(lines)
      if total_lines == 0:
        return ""

      s = 1 if start_line is None else start_line
      if s < 1 or s > total_lines:
        return f"Error: start_line {start_line} is out of range. The backup file has {total_lines} lines."

      e = total_lines if end_line is None else end_line
      if e < s:
        return f"Error: end_line {end_line} cannot be less than start_line {s}."

      was_clamped = False
      if e > total_lines:
        e = total_lines
        was_clamped = True

      selected_lines = lines[s-1:e]
      if line_numbers:
        content = "".join(f"{s + idx}: {line}" for idx, line in enumerate(selected_lines))
      else:
        content = "".join(selected_lines)

      if was_clamped:
        sep = "\n\n" if not content.endswith("\n") else "\n"
        content += f"{sep}[WARNING: Requested end_line ({end_line}) exceeds total backup file lines ({total_lines}). Returned lines {s} to {total_lines} (end of file).]"

      if len(content) > max_chars:
        content = content[:max_chars] + f"\n\n[WARNING: Backup file section is too large and has been truncated.]"
      return content
      
  except Exception as e:
    return f"Error reading backup file: {str(e)}"


