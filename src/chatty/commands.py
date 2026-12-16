import json
import os
from typing import Dict, Callable, Any, List, Optional

from rich.console import Console
from rich.panel import Panel
from chatty.utils import load_system_prompt_from_file

console = Console()


def cmd_exit(session: Any, arg: str) -> bool:
  session.auto_save_session()
  session.cleanup_scratch(prompt=True)
  session.cleanup_background_commands()
  console.print("[bold green]Goodbye![/bold green]")
  return False


def cmd_clear(session: Any, arg: str) -> bool:
  session.messages.clear()
  console.print("[bold green]Conversation history cleared.[/bold green]")
  return True


def cmd_compress(session: Any, arg: str) -> bool:
  arg = arg.strip()
  keep_messages = None
  if arg:
    try:
      keep_messages = int(arg)
      if keep_messages < 0:
        console.print("[bold red]Error: Number of messages to keep must be non-negative.[/bold red]")
        return True
    except ValueError:
      console.print("[bold red]Error: Invalid argument for /compress. Must be an integer representing N messages to keep.[/bold red]")
      return True
  session.compress_context(keep_messages=keep_messages)
  return True


def cmd_help(session: Any, arg: str) -> bool:
  session.show_help()
  return True


def cmd_status(session: Any, arg: str) -> bool:
  session.show_status()
  return True


def cmd_tool_stats(session: Any, arg: str) -> bool:
  session.show_tool_stats()
  return True


def cmd_provider(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    console.print(f"Current provider: [bold cyan]{session.provider}[/bold cyan]")
  else:
    session.provider = arg
    session.init_client()
    session.update_available_models_async()
    console.print(f"Switched provider to: [bold green]{session.provider}[/bold green]")
    from chatty.providers import PROVIDER_KEYS
    if arg not in PROVIDER_KEYS:
      console.print("[bold yellow]Remember:[/bold yellow] Use '/url <api_url>' and '/api_key <key>' to configure your custom endpoint.")
  return True


def cmd_model(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    console.print(f"Current model: [bold cyan]{session.model}[/bold cyan]")
    return True

  # Try to parse as integer (1-based ID)
  try:
    idx = int(arg)
    if 1 <= idx <= len(session.models):
      new_model = session.models[idx - 1]
      session.model = new_model
      console.print(f"Switched model to: [bold green]{new_model}[/bold green] (ID: {idx})")
    else:
      console.print(f"[bold red]Error: Invalid model ID '{arg}'. Available IDs: 1 to {len(session.models)}.[/bold red]")
  except ValueError:
    # Treat as model name
    if arg in session.models:
      session.model = arg
      idx = session.models.index(arg) + 1
      console.print(f"Switched model to: [bold green]{arg}[/bold green] (ID: {idx})")
    else:
      session.models.append(arg)
      session.model = arg
      console.print(f"Added and switched model to: [bold green]{arg}[/bold green] (ID: {len(session.models)})")
  return True


def cmd_oracle(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    oracle = session.get_oracle_model()
    if oracle:
      console.print(f"Current oracle model: [bold cyan]{oracle}[/bold cyan]")
    else:
      console.print("Current oracle model is not configured (No oracle tool is active).")
    return True

  session.oracle_model = arg
  console.print(f"Switched oracle model to: [bold green]{arg}[/bold green]")
  return True


def cmd_discovery_model(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    disc_model = session.get_discovery_model()
    if getattr(session.config, "discovery_model", None):
      console.print(f"Current discovery model: [bold cyan]{disc_model}[/bold cyan]")
    else:
      console.print(f"Discovery model is not explicitly configured (defaulting to active model: [bold cyan]{disc_model}[/bold cyan]).")
    return True

  session.discovery_model = arg
  console.print(f"Switched discovery model to: [bold green]{arg}[/bold green]")
  return True


def filter_models(available_models: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
  """Filters and sorts available models based on user query conditions.

  Supports combining multiple conditions with AND logic:
  - Cost/Price: cost<0.1, price<=0.5, cost>0.01, cost=0, out_cost<0.5
  - Context: context>=1M, context>=128k, ctx>32k, context<=2M (k and m multipliers)
  - Size: size<5g, size<=10gb, size>1g (supports g, m, k units)
  - Category / Flags: cat:vision, is:vision, cat:free, is:free
  - Sorting: sort:cost, sort:context, sort:newest, sort:size
  - Free text: keywords matching model id or name (e.g. qwen, coder)
  """
  if not available_models:
    return []

  import re
  import shlex

  # Normalize spaces around comparison operators: e.g. "cost < 0.1" -> "cost<0.1"
  normalized_query = re.sub(
    r'(?i)\b(cost|price|in_cost|out_cost|output_cost|pricing_output|context|ctx|size)\s*([<>=!]+)\s*',
    r'\1\2',
    query
  )
  # Replace commas with spaces
  normalized_query = normalized_query.replace(",", " ")

  try:
    tokens = shlex.split(normalized_query)
  except ValueError:
    tokens = normalized_query.split()

  predicates = []
  text_filters = []
  sort_by = None

  for token in tokens:
    token_lower = token.lower()

    # Skip ellipsis, punctuation, and conjunctions
    if token in ("...", "..", ".") or token_lower in ("and", "&&"):
      continue

    # 1. Input Cost/Price Filter (e.g. cost<0.1, price<=0.5, cost>0.01, cost=0)
    cost_match = re.match(r'^(?:cost|price|in_cost)(<=|>=|<|>|==|=|!=)\$?(\d+(?:\.\d+)?)$', token_lower)
    if cost_match:
      op = cost_match.group(1)
      val = float(cost_match.group(2))
      if op == "<":
        predicates.append(lambda m, v=val: float(m.get("pricing_input") or 0) < v)
      elif op == "<=":
        predicates.append(lambda m, v=val: float(m.get("pricing_input") or 0) <= v)
      elif op == ">":
        predicates.append(lambda m, v=val: float(m.get("pricing_input") or 0) > v)
      elif op == ">=":
        predicates.append(lambda m, v=val: float(m.get("pricing_input") or 0) >= v)
      elif op in ("=", "=="):
        predicates.append(lambda m, v=val: abs(float(m.get("pricing_input") or 0) - v) < 1e-9)
      elif op == "!=":
        predicates.append(lambda m, v=val: abs(float(m.get("pricing_input") or 0) - v) >= 1e-9)
      continue

    # Output cost filter (e.g. out_cost<0.5)
    out_cost_match = re.match(r'^(?:out_cost|output_cost|pricing_output)(<=|>=|<|>|==|=|!=)\$?(\d+(?:\.\d+)?)$', token_lower)
    if out_cost_match:
      op = out_cost_match.group(1)
      val = float(out_cost_match.group(2))
      if op == "<":
        predicates.append(lambda m, v=val: float(m.get("pricing_output") or 0) < v)
      elif op == "<=":
        predicates.append(lambda m, v=val: float(m.get("pricing_output") or 0) <= v)
      elif op == ">":
        predicates.append(lambda m, v=val: float(m.get("pricing_output") or 0) > v)
      elif op == ">=":
        predicates.append(lambda m, v=val: float(m.get("pricing_output") or 0) >= v)
      elif op in ("=", "=="):
        predicates.append(lambda m, v=val: abs(float(m.get("pricing_output") or 0) - v) < 1e-9)
      elif op == "!=":
        predicates.append(lambda m, v=val: abs(float(m.get("pricing_output") or 0) - v) >= 1e-9)
      continue

    # 2. Context Length Filter (e.g. context>=1M, ctx>=32k, context<128k)
    ctx_match = re.match(r'^(?:context|ctx)(<=|>=|<|>|==|=|!=)(\d+(?:\.\d+)?)([kmb]?)$', token_lower)
    if ctx_match:
      op = ctx_match.group(1)
      num = float(ctx_match.group(2))
      unit = ctx_match.group(3)
      if unit == "m":
        target_ctx = int(num * 1_000_000)
      elif unit == "k":
        target_ctx = int(num * 1_000)
      else:
        target_ctx = int(num)

      def check_ctx(m, o=op, target=target_ctx):
        c = m.get("context")
        if c is None:
          return False
        c = int(c)
        if o == "<":
          return c < target
        elif o == "<=":
          return c <= target
        elif o == ">":
          return c > target
        elif o == ">=":
          return c >= target
        elif o in ("=", "=="):
          return c == target
        elif o == "!=":
          return c != target
        return True

      predicates.append(check_ctx)
      continue

    # 3. Size Filter (e.g. size<5g, size<=10gb, size>1g)
    size_match = re.match(r'^size(<=|>=|<|>|==|=|!=)(\d+(?:\.\d+)?)([gmk]?b?)$', token_lower)
    if size_match:
      op = size_match.group(1)
      num = float(size_match.group(2))
      unit = size_match.group(3)
      if "g" in unit:
        target_bytes = int(num * (1024**3))
      elif "m" in unit:
        target_bytes = int(num * (1024**2))
      elif "k" in unit:
        target_bytes = int(num * 1024)
      else:
        target_bytes = int(num * (1024**3)) if num < 1024 else int(num)

      def check_size(m, o=op, target=target_bytes):
        s = m.get("size")
        if s is None:
          return False
        s = int(s)
        if o == "<":
          return s < target
        elif o == "<=":
          return s <= target
        elif o == ">":
          return s > target
        elif o == ">=":
          return s >= target
        elif o in ("=", "=="):
          return s == target
        elif o == "!=":
          return s != target
        return True

      predicates.append(check_size)
      continue

    # 4. Category / Flag Filter (e.g. cat:vision, is:vision, cat:free, is:free)
    if token_lower.startswith(("cat:", "is:")):
      cat_val = token_lower.split(":", 1)[1]
      if cat_val in ("vision", "image", "multimodal"):
        def check_vision(m):
          arch = m.get("architecture")
          if isinstance(arch, dict):
            mods = arch.get("input_modalities") or []
            if "image" in mods or "video" in mods:
              return True
          m_id = str(m.get("id") or "").lower()
          m_name = str(m.get("name") or "").lower()
          return "vision" in m_id or "vision" in m_name
        predicates.append(check_vision)
      elif cat_val == "free":
        predicates.append(lambda m: float(m.get("pricing_input") or 0) == 0 and float(m.get("pricing_output") or 0) == 0)
      continue

    # 5. Sorting Option (e.g. sort:cost, sort:context, sort:newest, sort:size)
    if token_lower.startswith("sort:"):
      sort_val = token_lower[5:]
      if sort_val in ("cost", "price"):
        sort_by = "cost"
      elif sort_val in ("context", "ctx"):
        sort_by = "context"
      elif sort_val in ("newest", "date"):
        sort_by = "newest"
      elif sort_val == "size":
        sort_by = "size"
      continue

    # 6. Freestanding text filter
    text_filters.append(token_lower)

  results = []
  for m in available_models:
    m_id = str(m.get("id") or "").lower()
    m_name = str(m.get("name") or "").lower()

    if text_filters and not all(f in m_id or f in m_name for f in text_filters):
      continue

    if not all(pred(m) for pred in predicates):
      continue

    results.append(m)

  # Perform sorting
  if sort_by == "cost":
    results.sort(key=lambda x: float(x.get("pricing_input") or 0))
  elif sort_by == "context":
    results.sort(key=lambda x: int(x.get("context") or 0), reverse=True)
  elif sort_by == "newest":
    results.sort(key=lambda x: float(x.get("created") or 0), reverse=True)
  elif sort_by == "size":
    results.sort(key=lambda x: int(x.get("size") or 0), reverse=True)

  return results


def cmd_models(session: Any, arg: str) -> bool:
  parts = arg.strip().split(maxsplit=1)
  if not parts:
    # List current models
    if not hasattr(session, "models") or not session.models:
      console.print("[bold yellow]No models configured.[/bold yellow]")
      return True
    
    from rich.table import Table
    table = Table(title="Configured Models", show_header=True, header_style="bold magenta")
    table.add_column("ID", style="cyan", justify="right")
    table.add_column("Active", style="green", justify="center")
    table.add_column("Model Name", style="white")
    
    for idx, m in enumerate(session.models):
      is_active = "[bold green]*[/bold green]" if m == session.model else ""
      table.add_row(str(idx + 1), is_active, m)
    
    console.print(table)
    console.print("\n[bold]Usage:[/bold]")
    console.print("  [cyan]/model <ID>[/cyan] - Switch to model by ID")
    console.print("  [cyan]/models add <model_name>[/cyan] - Add a new model")
    console.print("  [cyan]/models remove <ID or model_name>[/cyan] - Remove a model")
    console.print("  [cyan]/models available [--refresh][/cyan] - List available models from active provider")
    console.print("  [cyan]/models search <query>[/cyan] - Search available models from active provider")
    console.print("  [cyan]/models info <ID or model_name>[/cyan] - Show detailed information about a model")
    return True

  subcmd = parts[0].lower()
  if subcmd == "add":
    if len(parts) < 2:
      console.print("[bold red]Error: Usage: /models add <model_name>[/bold red]")
      return True
    model_name = parts[1].strip()
    if model_name in session.models:
      console.print(f"[bold yellow]Model '{model_name}' is already in the list.[/bold yellow]")
    else:
      session.models.append(model_name)
      console.print(f"[bold green]Added model:[/bold green] {model_name} (ID: {len(session.models)})")
  elif subcmd in ("remove", "delete", "rm"):
    if len(parts) < 2:
      console.print("[bold red]Error: Usage: /models remove <ID or model_name>[/bold red]")
      return True
    if len(session.models) <= 1:
      console.print("[bold red]Error: Cannot remove the last model. At least one model must remain.[/bold red]")
      return True
    target = parts[1].strip()
    
    # Try to parse target as ID
    removed_model = None
    try:
      idx = int(target)
      if 1 <= idx <= len(session.models):
        removed_model = session.models.pop(idx - 1)
      else:
        console.print(f"[bold red]Error: Invalid model ID '{target}'. Available IDs: 1 to {len(session.models)}.[/bold red]")
        return True
    except ValueError:
      # Treat target as model name
      if target in session.models:
        session.models.remove(target)
        removed_model = target
      else:
        console.print(f"[bold red]Error: Model '{target}' not found in list.[/bold red]")
        return True
    
    if removed_model:
      console.print(f"[bold green]Removed model:[/bold green] {removed_model}")
      # If we removed the active model, switch to another one
      if session.model == removed_model:
        session.model = session.models[0]
        console.print(f"Active model switched to: [bold green]{session.model}[/bold green]")
  elif subcmd == "available":
    force_refresh = False
    if len(parts) > 1:
      force_refresh = "--refresh" in parts[1] or "-r" in parts[1]
    
    if force_refresh or not getattr(session, "available_models", None):
      console.print("[yellow]Refreshing available models list...[/yellow]")
      from chatty.llm import fetch_available_models
      session.available_models = fetch_available_models(session, force_refresh=True)
      
    if not getattr(session, "available_models", None):
      console.print("[bold red]No available models found or failed to query provider.[/bold red]")
      return True
      
    from rich.table import Table
    table = Table(title=f"Available Models from {session.provider.upper()}", show_header=True, header_style="bold magenta")
    
    if session.provider == "openrouter" or any("pricing_input" in m for m in session.available_models):
      table.add_column("Model ID", style="cyan")
      table.add_column("Name", style="white")
      table.add_column("Context Length", style="green", justify="right")
      table.add_column("Input (per 1M)", style="yellow", justify="right")
      table.add_column("Output (per 1M)", style="yellow", justify="right")
      
      # Top 15 most popular models from the fetched registry
      for m in session.available_models[:15]:
        table.add_row(
          m.get("id", ""), 
          m.get("name", ""), 
          f"{m['context']:,}" if m.get("context") else "Unknown",
          f"${m.get('pricing_input', 0):.2f}",
          f"${m.get('pricing_output', 0):.2f}"
        )
      console.print(table)
      console.print("\n[dim]Only displaying the top 15 popular models. Search for other models using '/models search <query>'.[/dim]")
      
    elif session.provider == "ollama" or any("size" in m for m in session.available_models):
      table.add_column("Model Tag", style="cyan")
      table.add_column("Name", style="white")
      table.add_column("Size", style="green", justify="right")
      table.add_column("Quantization", style="yellow")
      
      for m in session.available_models:
        size_gb = m.get("size", 0) / (1024**3)
        quant = m.get("details", {}).get("quantization_level", "Unknown")
        table.add_row(m.get("id", ""), m.get("name", ""), f"{size_gb:.2f} GB", quant)
      console.print(table)
    else:
      table.add_column("Model ID", style="cyan")
      table.add_column("Name", style="white")
      for m in session.available_models:
        table.add_row(m.get("id", ""), m.get("name", ""))
      console.print(table)
      
  elif subcmd == "search":
    if len(parts) < 2:
      console.print("[bold red]Error: Usage: /models search <query>[/bold red]")
      return True

    query = parts[1].strip()
    results = filter_models(getattr(session, "available_models", []), query)

    if not results:
      console.print(f"[yellow]No models matching '{query}' found.[/yellow]")
      return True

    from rich.table import Table
    table = Table(title=f"Search Results for '{query}'", show_header=True, header_style="bold magenta")

    if session.provider == "openrouter" or any("pricing_input" in m for m in results):
      table.add_column("Model ID", style="cyan")
      table.add_column("Name", style="white")
      table.add_column("Context Length", style="green", justify="right")
      table.add_column("Input (per 1M)", style="yellow", justify="right")
      table.add_column("Output (per 1M)", style="yellow", justify="right")

      for m in results[:25]:
        p_in = m.get("pricing_input")
        p_out = m.get("pricing_output")
        table.add_row(
          m.get("id", ""),
          m.get("name", ""),
          f"{m['context']:,}" if m.get("context") else "Unknown",
          f"${p_in:.2f}" if p_in is not None else "$0.00",
          f"${p_out:.2f}" if p_out is not None else "$0.00"
        )
      console.print(table)
      if len(results) > 25:
        console.print(f"[dim]... and {len(results) - 25} more results. Refine your query to narrow down.[/dim]")
    elif session.provider == "ollama" or any("size" in m for m in results):
      table.add_column("Model Tag", style="cyan")
      table.add_column("Name", style="white")
      table.add_column("Size", style="green", justify="right")
      table.add_column("Quantization", style="yellow")

      for m in results:
        size_bytes = m.get("size") or 0
        size_gb = size_bytes / (1024**3)
        details = m.get("details") or {}
        quant = details.get("quantization_level", "Unknown") if isinstance(details, dict) else "Unknown"
        table.add_row(m.get("id", ""), m.get("name", ""), f"{size_gb:.2f} GB", quant)
      console.print(table)
    else:
      table.add_column("Model ID", style="cyan")
      table.add_column("Name", style="white")
      for m in results:
        table.add_row(m.get("id", ""), m.get("name", ""))
      console.print(table)
  elif subcmd == "info":
    if len(parts) < 2:
      console.print("[bold red]Error: Usage: /models info <ID or model_name>[/bold red]")
      return True
    target = parts[1].strip()
    resolved_name = target
    try:
      idx = int(target)
      if 1 <= idx <= len(session.models):
        resolved_name = session.models[idx - 1]
    except ValueError:
      pass
    from chatty.providers import parse_model_spec
    resolved_name, _ = parse_model_spec(resolved_name)
    if not getattr(session, "available_models", None):
      console.print("[yellow]Loading available models list...[/yellow]")
      from chatty.llm import fetch_available_models
      session.available_models = fetch_available_models(session)
    if not getattr(session, "available_models", None):
      console.print("[bold red]Error: No available models list found.[/bold red]")
      return True
    match = None
    for m in session.available_models:
      if m.get("id") == resolved_name:
        match = m
        break
    if not match:
      for m in session.available_models:
        if resolved_name.lower() in m.get("id", "").lower() or resolved_name.lower() in m.get("name", "").lower():
          match = m
          break
    if not match:
      console.print(f"[bold red]Error: Model '{target}' not found in available models list.[/bold red]")
      return True
    from rich.table import Table
    from rich.panel import Panel
    from datetime import datetime
    import re
    def extract_params(m):
      details = m.get("details")
      if details and isinstance(details, dict) and details.get("parameter_size"):
        return details["parameter_size"]
      text = (m.get('name', '') + ' ' + m.get('id', '') + ' ' + m.get('description', '')).lower()
      m1 = re.search(r'\b(\d+(?:\.\d+)?)\s*b\s*-\s*parameter', text)
      if m1: return m1.group(1) + 'B'
      m2 = re.search(r'\b(\d+(?:\.\d+)?)\s*b\s*active', text)
      if m2: return m2.group(1) + 'B'
      m3 = re.search(r'\b(\d+(?:\.\d+)?)\s*billion\b', text)
      if m3: return m3.group(1) + 'B'
      m4 = re.findall(r'\b(\d+(?:\.\d+)?)\s*b\b', text)
      for val in m4:
        if val not in ('4', '3', '2', '1'):
          return val + 'B'
      return "Unknown"
    table = Table(show_header=False, box=None, expand=True)
    table.add_column("Key", style="cyan", width=22)
    table.add_column("Value", style="white")
    table.add_row("Model ID", match.get("id", "Unknown"))
    table.add_row("Model Name", match.get("name", "Unknown"))
    if "pricing_input" in match or "context" in match or session.provider == "openrouter":
      created_ts = match.get("created")
      created_str = "Unknown"
      if created_ts:
        try:
          created_str = datetime.fromtimestamp(created_ts).strftime("%Y-%m-%d")
        except Exception:
          pass
      table.add_row("Created Date", created_str)
      table.add_row("Knowledge Cutoff", match.get("knowledge_cutoff") or "Unknown")
      ctx = match.get("context")
      table.add_row("Context Length", f"{ctx:,} tokens" if ctx else "Unknown")
      in_cost = match.get("pricing_input", 0)
      out_cost = match.get("pricing_output", 0)
      table.add_row("Pricing (Input/1M)", f"${in_cost:.2f}")
      table.add_row("Pricing (Output/1M)", f"${out_cost:.2f}")
      if match.get("hugging_face_id"):
        table.add_row("Hugging Face ID", match.get("hugging_face_id"))
      arch = match.get("architecture")
      if arch and isinstance(arch, dict):
        table.add_row("Architecture Modality", arch.get("modality") or "Unknown")
        table.add_row("Tokenizer", arch.get("tokenizer") or "Unknown")
        if arch.get("instruct_type"):
          table.add_row("Instruct Type", arch.get("instruct_type"))
      table.add_row("Estimated Parameters", extract_params(match))
      desc = match.get("description")
    elif "size" in match or "details" in match or session.provider == "ollama":
      size_bytes = match.get("size", 0)
      size_gb = size_bytes / (1024**3)
      table.add_row("Size", f"{size_gb:.2f} GB ({size_bytes:,} bytes)")
      details = match.get("details", {})
      if details and isinstance(details, dict):
        table.add_row("Format", details.get("format") or "Unknown")
        table.add_row("Family", details.get("family") or "Unknown")
        if details.get("families"):
          table.add_row("Families", ", ".join(details["families"]))
        table.add_row("Parameter Size", details.get("parameter_size") or "Unknown")
        table.add_row("Quantization Level", details.get("quantization_level") or "Unknown")
      desc = None
    else:
      desc = None
    from rich.console import Group
    elements = [table]
    if desc:
      elements.append(Panel(desc, title="Description", border_style="dim white", expand=True))
    console.print(Panel(Group(*elements), title=f"Model Information: {match.get('name', 'Unknown')}", border_style="magenta", expand=True))
  else:
    console.print(f"[bold red]Unknown models command '{subcmd}'. Use '/models' to list, '/models add <name>', '/models remove <id/name>', '/models available', '/models search <query>', or '/models info <id/name>'.[/bold red]")
  return True


def cmd_sandbox(session: Any, arg: str) -> bool:
  if not arg:
    console.print(f"Current sandbox path: [bold cyan]{session.sandbox}[/bold cyan]")
  else:
    abs_p = os.path.abspath(arg)
    os.makedirs(abs_p, exist_ok=True)
    session.sandbox = abs_p
    session.load_skills()
    console.print(f"Sandbox updated to: [bold green]{session.sandbox}[/bold green]")
  return True


def cmd_context(session: Any, arg: str) -> bool:
  if not arg:
    console.print(f"Current context size: [bold cyan]{session.context_size}[/bold cyan] tokens")
  else:
    try:
      session.context_size = int(arg)
      console.print(f"Context size updated to: [bold green]{session.context_size}[/bold green] tokens")
    except ValueError:
      console.print("[bold red]Error: Context size must be an integer.[/bold red]")
  return True


def cmd_loops(session: Any, arg: str) -> bool:
  if not arg:
    console.print(f"Current max loop limit: [bold cyan]{session.max_loops}[/bold cyan]")
  else:
    try:
      session.max_loops = int(arg)
      console.print(f"Max loop limit updated to: [bold green]{session.max_loops}[/bold green]")
    except ValueError:
      console.print("[bold red]Error: Max loops must be an integer.[/bold red]")
  return True


def cmd_api_key(session: Any, arg: str) -> bool:
  if not arg:
    console.print("API Key: [dim](hidden)[/dim]")
  else:
    session.api_key = arg
    session.init_client()
    session.update_available_models_async(force_refresh=True)
    console.print("[bold green]API key updated successfully.[/bold green]")
  return True




def cmd_system(session: Any, arg: str) -> bool:
  if not arg:
    console.print(Panel(session.system_prompt, title="Current System Prompt", border_style="cyan"))
  else:
    session.system_prompt = arg
    console.print("[bold green]System prompt updated.[/bold green]")
  return True


def cmd_load(session: Any, arg: str) -> bool:
  if not arg:
    console.print("[bold red]Error: Usage: /load <file_path> [append|replace][/bold red]")
  else:
    parts = arg.strip().rsplit(maxsplit=1)
    opt = "append"
    file_path = arg.strip()
    if len(parts) == 2 and parts[1].lower() in ("append", "replace"):
      file_path = parts[0].strip()
      opt = parts[1].lower()
    file_path = os.path.expanduser(file_path)
    try:
      loaded_prompt = load_system_prompt_from_file(file_path)
      if opt == "replace":
        session.system_prompt = loaded_prompt
        console.print(f"[bold green]System prompt replaced with content from {file_path}[/bold green]")
      else:
        session.system_prompt += f"\n\n{loaded_prompt}"
        console.print(f"[bold green]Appended prompt content from {file_path} to system prompt.[/bold green]")
    except Exception as e:
      console.print(f"[bold red]Error loading prompt file: {str(e)}[/bold red]")
  return True


def cmd_save(session: Any, arg: str) -> bool:
  if not arg:
    console.print("[bold red]Error: Usage: /save_session <file_path>[/bold red]")
  else:
    try:
      session.save_session(arg.strip())
      console.print(f"[bold green]Session saved successfully to {arg.strip()}[/bold green]")
    except Exception as e:
      console.print(f"[bold red]Error saving session: {str(e)}[/bold red]")
  return True


def cmd_load_session(session: Any, arg: str) -> bool:
  if not arg:
    console.print("[bold red]Error: Usage: /load_session <file_path|ID>[/bold red]")
  else:
    try:
      session.load_session(arg.strip())
      console.print(f"[bold green]Session loaded successfully from {arg.strip()}[/bold green]")
    except Exception as e:
      console.print(f"[bold red]Error loading session: {str(e)}[/bold red]")
  return True


def cmd_list_sessions(session: Any, arg: str) -> bool:
  from chatty.session_cache import list_cached_sessions
  sessions = list_cached_sessions(session.sandbox)
  if not sessions:
    console.print("[yellow]No cached sessions found in .chatty/cache.[/yellow]")
    return True

  from rich.table import Table
  table = Table(title="Cached Sessions", show_header=True, header_style="bold magenta")
  table.add_column("ID", style="bold cyan")
  table.add_column("Timestamp", style="yellow")
  table.add_column("Size", style="green")

  for s in sessions:
    table.add_row(s["id"], s["formatted_time"], s["formatted_size"])

  console.print(table)
  console.print("\nUse [cyan]/load_session <ID>[/cyan] to restore a session.")
  return True


def cmd_tools(session: Any, arg: str) -> bool:
  session.show_tools()
  return True


def cmd_skill(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    available = sorted(session.ondemand_skills.keys())
    active = sorted(session.explicit_skills)
    console.print("[bold cyan]On-demand Skills Status:[/bold cyan]")
    console.print(f"  Available on-demand skills: {', '.join(available) if available else 'None'}")
    console.print(f"  Explicitly loaded: {', '.join(active) if active else 'None'}")
    return True

  names = arg.split()
  if len(names) == 1 and names[0].lower() == "clear":
    session.explicit_skills.clear()
    console.print("[bold green]All explicitly loaded on-demand skills cleared.[/bold green]")
    return True

  for name in names:
    if name in session.ondemand_skills:
      if name not in session.explicit_skills:
        session.explicit_skills.append(name)
      console.print(f"Skill [bold cyan]{name}[/bold cyan] loaded on-demand.")
    else:
      console.print(f"[bold red]Error: On-demand skill '{name}' not found.[/bold red]")
  return True


def cmd_history(session: Any, arg: str) -> bool:
  if not session.messages:
    console.print("[bold yellow]Conversation history is empty.[/bold yellow]")
    return True

  arg = arg.strip()
  if arg:
    try:
      idx = int(arg)
    except ValueError:
      console.print("[bold red]Error: History index must be an integer.[/bold red]")
      return True

    total = len(session.messages)
    if idx < 0:
      msg_idx = total + idx + 1
    else:
      msg_idx = idx

    if not (1 <= msg_idx <= total):
      console.print(f"[bold red]Error: Invalid history index '{arg}'. Available indices: 1 to {total} (or negative indexes -1 to -{total}).[/bold red]")
      return True

    msg = session.messages[msg_idx - 1]
    role = msg.get("role", "unknown")
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or msg.get("reasoning")

    console.print(f"[bold cyan]History Entry {msg_idx} of {total}[/bold cyan]")
    
    metadata_lines = []
    metadata_lines.append(f"  [bold]Role:[/bold] {role}")
    if "name" in msg:
      metadata_lines.append(f"  [bold]Name:[/bold] {msg['name']}")
    if "tool_call_id" in msg:
      metadata_lines.append(f"  [bold]Tool Call ID:[/bold] {msg['tool_call_id']}")

    tok = session.count_tokens_estimate(content)
    if reasoning:
      tok += session.count_tokens_estimate(reasoning)
    metadata_lines.append(f"  [bold]Estimated Tokens:[/bold] {tok}")
    
    console.print("\n".join(metadata_lines))
    console.print()

    if reasoning:
      console.print(Panel(reasoning.strip(), title="🧠 Thinking Process", border_style="yellow"))
      console.print()

    if content.strip():
      from rich.markdown import Markdown
      if role == "assistant":
        border_style = "green"
        title = "🤖 Assistant Response"
      elif role == "user":
        border_style = "blue"
        title = "👤 User Message"
      elif role == "system":
        border_style = "magenta"
        title = "⚙️ System Instructions"
      elif role == "tool":
        border_style = "cyan"
        title = f"🛠️ Tool Output ({msg.get('name', 'unknown')})"
      else:
        border_style = "white"
        title = f"Message ({role})"
        
      console.print(Panel(Markdown(content.strip()), title=title, border_style=border_style))
      console.print()

    if "tool_calls" in msg and msg["tool_calls"]:
      from rich.table import Table
      
      table = Table(show_header=True, header_style="bold magenta", box=None, expand=True)
      table.add_column("Tool Name", style="green", width=25)
      table.add_column("Arguments", style="white")
      
      for tc in msg["tool_calls"]:
        func = tc.get("function", {})
        table.add_row(func.get("name", ""), func.get("arguments", ""))
      
      console.print(Panel(table, title="🛠️ Tool Calls", border_style="yellow"))
      console.print()

    return True

  console.print("[bold cyan]Conversation History (estimated tokens):[/bold cyan]")
  for idx, msg in enumerate(session.messages):
    role = msg["role"]
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or msg.get("reasoning")
    display_text = ""
    if reasoning:
      display_text += f"[Thinking: {reasoning[:60]}...]\n"
    display_text += content
    if "tool_calls" in msg:
      display_text += f"\n[Calls tools: {[tc['function']['name'] for tc in msg['tool_calls']]}]"
    tok = session.count_tokens_estimate(content)
    if reasoning:
      tok += session.count_tokens_estimate(reasoning)
    snippet = display_text[:80].replace("\n", " ")
    console.print(f" {idx + 1}. [bold]{role}[/bold]: {snippet}... ({tok} tokens)")
  return True


def cmd_undo(session: Any, arg: str) -> bool:
  try:
    count = int(arg.strip()) if arg.strip() else 1
  except ValueError:
    console.print("[bold red]Error: Undo count must be an integer.[/bold red]")
    return True

  if count < 1:
    console.print("[bold red]Error: Undo count must be at least 1.[/bold red]")
    return True

  undone_turns = 0
  for _ in range(count):
    popped_assistant_tool = 0
    while session.messages and session.messages[-1].get("role") in ("tool", "assistant"):
      session.messages.pop()
      popped_assistant_tool += 1
    if session.messages and session.messages[-1].get("role") == "user":
      user_msg = session.messages.pop()
      content = user_msg.get("content") or ""
      console.print(f"[bold green]Undone turn {undone_turns + 1}:[/bold green] Popped {popped_assistant_tool} assistant/tool messages and user prompt: '[yellow]{content}[/yellow]'")
      undone_turns += 1
    else:
      if popped_assistant_tool > 0:
        console.print(f"[bold green]Undone turn {undone_turns + 1}:[/bold green] Popped {popped_assistant_tool} assistant/tool messages (no user prompt found).")
        undone_turns += 1
      else:
        break

  if undone_turns == 0:
    console.print("[bold yellow]History is empty or has no messages to undo.[/bold yellow]")
  return True


def cmd_pop(session: Any, arg: str) -> bool:
  if not arg.strip():
    console.print("[bold red]Error: Usage: /pop <index>[/bold red]")
    return True

  try:
    index = int(arg.strip())
  except ValueError:
    console.print("[bold red]Error: Message index must be an integer.[/bold red]")
    return True

  total = len(session.messages)
  if index < 1 or index > total:
    console.print(f"[bold red]Error: Message index must be between 1 and {total}.[/bold red]")
    return True

  pop_start = index - 1
  popped_messages = session.messages[pop_start:]
  session.messages = session.messages[:pop_start]
  console.print(f"[bold green]Truncated history.[/bold green] Popped {len(popped_messages)} messages from index {index} onwards.")
  return True


def cmd_whitelist(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    # No argument: display the whitelist table
    session.show_whitelist()
    return True
    
  parts = arg.split(maxsplit=2)
  subcmd = parts[0].lower()
  
  if subcmd == "clear":
    session.clear_whitelist_paths()
    console.print("[bold green]Whitelisted paths cleared successfully.[/bold green]")
    
  elif subcmd == "add":
    if len(parts) < 2:
      console.print("[bold red]Usage: /whitelist add <path> [ro|rw][/bold red]")
      return True
    path = parts[1]
    mode = parts[2].lower() if len(parts) >= 3 else "rw"
    
    if mode not in ("ro", "rw"):
      console.print("[bold red]Invalid permission mode. Choose 'ro' (Read-Only) or 'rw' (Read-Write).[/bold red]")
      return True
      
    abs_path = session.add_whitelist_path(path, mode)
    if mode == "ro":
      console.print(f"[bold green]Added Read-Only path:[/bold green] {abs_path}")
    else:
      console.print(f"[bold green]Added Read-Write path:[/bold green] {abs_path}")
      
  elif subcmd == "remove":
    if len(parts) < 2:
      console.print("[bold red]Usage: /whitelist remove <path>[/bold red]")
      return True
    path = parts[1]
    abs_path, removed = session.remove_whitelist_path(path)
      
    if removed:
      console.print(f"[bold green]Removed path from whitelist:[/bold green] {abs_path}")
    else:
      console.print(f"[bold red]Path not found in whitelist:[/bold red] {abs_path}")
      
  else:
    console.print(f"[bold red]Unknown whitelist command '{subcmd}'. Use 'clear', 'add <path> [ro|rw]', or 'remove <path>'.[/bold red]")
    
  return True


def cmd_config(session: Any, arg: str) -> bool:
  from rich.table import Table
  from chatty.config_specs import CONFIG_SPECS

  arg = arg.strip()
  if not arg:
    table = Table(title="Configuration Settings", show_header=True, header_style="bold magenta")
    table.add_column("Parameter", style="cyan")
    table.add_column("Value", style="green")
    table.add_column("Type", style="dim white")
    table.add_column("Description", style="white")
    for key, spec in sorted(CONFIG_SPECS.items()):
      val = getattr(session, key, None)
      table.add_row(key, str(val), spec.type.__name__, spec.description)
    console.print(table)
    return True

  if "=" in arg:
    parts = arg.split("=", 1)
    key = parts[0].strip().lower()
    val_str = parts[1].strip()

    if key not in CONFIG_SPECS:
      console.print(f"[bold red]Error: '{key}' is not a configurable parameter.[/bold red]")
      console.print(f"Allowed parameters: {', '.join(sorted(CONFIG_SPECS.keys()))}")
      return True

    spec = CONFIG_SPECS[key]
    try:
      parsed_val = spec.parse_value(val_str)
      setattr(session, key, parsed_val)
      if key == "profile":
        from chatty.profiles import get_profile
        session.agent_profile = get_profile(str(parsed_val))
        session.config.profile = session.agent_profile.name
        if not getattr(session.config, "system_prompt_override", None):
          session.system_prompt = session.agent_profile.default_system_prompt
      console.print(f"[bold green]Configuration updated:[/bold green] {key} = [cyan]{parsed_val}[/cyan]")
    except ValueError as e:
      console.print(f"[bold red]Error parsing value for '{key}': {str(e)}[/bold red]")
  else:
    key = arg.strip().lower()
    if key not in CONFIG_SPECS:
      console.print(f"[bold red]Error: '{key}' is not a configurable parameter.[/bold red]")
      console.print(f"Allowed parameters: {', '.join(sorted(CONFIG_SPECS.keys()))}")
      return True
    spec = CONFIG_SPECS[key]
    val = getattr(session, key, None)
    console.print(f"{key} = [bold green]{val}[/bold green] (type: {spec.type.__name__})")
    console.print(f"[dim]{spec.description}[/dim]")

  return True


def cmd_backups(session: Any, arg: str) -> bool:
  arg = arg.strip()
  from chatty.backup import get_backups_dir, list_backups
  
  backups_dir = get_backups_dir(session.sandbox)
  if not os.path.exists(backups_dir):
    console.print("[bold yellow]No backups directory found. No backups have been created yet.[/bold yellow]")
    return True
    
  if not arg:
    console.print("[bold cyan]Files with available backups:[/bold cyan]")
    found_any = False
    for root, dirs, files in os.walk(backups_dir):
      bak_files = [f for f in files if f.endswith(".bak")]
      if bak_files:
        rel_file_path = os.path.relpath(root, backups_dir)
        console.print(f"  - [green]{rel_file_path}[/green] ({len(bak_files)} backup(s) available)")
        found_any = True
    if not found_any:
      console.print("  No backups found.")
    console.print("\nUse [cyan]/backups <file_path>[/cyan] to view details of a specific file's backups.")
    return True
    
  backups = list_backups(session.sandbox, arg)
  if not backups:
    console.print(f"[bold yellow]No backups found for file '{arg}'.[/bold yellow]")
    return True
    
  console.print(f"[bold cyan]Backups for file '{arg}' (newest first):[/bold cyan]")
  for idx, (ts, time_str) in enumerate(backups, 1):
    console.print(f"  {idx}. [yellow]{time_str}[/yellow] (timestamp: {ts})")
  console.print(f"\nUse [cyan]/restore {arg} [index_or_timestamp][/cyan] to restore a specific backup.")
  return True


def cmd_restore(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    console.print("[bold red]Error: Usage: /restore <file_path> [index_or_timestamp][/bold red]")
    return True
    
  parts = arg.split(maxsplit=1)
  file_path = parts[0]
  target = parts[1].strip() if len(parts) > 1 else None
  
  from chatty.backup import list_backups, restore_backup
  
  backups = list_backups(session.sandbox, file_path)
  if not backups:
    console.print(f"[bold red]Error: No backups found for '{file_path}'.[/bold red]")
    return True
    
  timestamp = None
  if target:
    try:
      idx = int(target)
      if 1 <= idx <= len(backups):
        timestamp = backups[idx - 1][0]
      else:
        timestamp = idx
    except ValueError:
      console.print(f"[bold red]Error: Invalid index or timestamp '{target}'.[/bold red]")
      return True
      
  res = restore_backup(session.sandbox, file_path, timestamp)
  if res.startswith("Error"):
    console.print(f"[bold red]{res}[/bold red]")
  else:
    console.print(f"[bold green]{res}[/bold green]")
  return True


def cmd_copy(session: Any, arg: str) -> bool:
  """Extracts code blocks or the full markdown response from the last assistant message and copies to clipboard."""
  assistant_msgs = [m for m in session.messages if m.get("role") == "assistant" and m.get("content")]
  if not assistant_msgs:
    console.print("[bold red]No assistant response found in this session yet.[/bold red]")
    return True

  last_content = assistant_msgs[-1]["content"]
  arg = arg.strip().lower()

  import re
  blocks = re.findall(r"```(\w*)\r?\n(.*?)\r?\n```", last_content, re.DOTALL)

  if arg in ("all", "full", "raw", "response", "0"):
    from chatty.utils import copy_to_clipboard
    if copy_to_clipboard(last_content):
      console.print("[bold green]Copied full assistant response to clipboard.[/bold green]")
    else:
      console.print("[bold red]Failed to copy to clipboard. Please install a clipboard utility (e.g. xclip, xsel, or wl-copy).[/bold red]")
    return True

  if not blocks:
    console.print("[bold red]No code blocks found in the last assistant response.[/bold red]")
    console.print("[dim]Tip: Use '/copy all' to copy the entire assistant response.[/dim]")
    return True

  if arg:
    try:
      idx = int(arg)
      if not (1 <= idx <= len(blocks)):
        console.print(f"[bold red]Error: Invalid code block index {idx}. Choose between 1 and {len(blocks)} (or 'all').[/bold red]")
        return True
      selected_block = blocks[idx - 1]
      selected_index = idx
    except ValueError:
      console.print("[bold red]Error: Block index must be a number or 'all'.[/bold red]")
      return True
  else:
    if len(blocks) == 1:
      selected_block = blocks[0]
      selected_index = 1
    else:
      # Multiple blocks, show list
      console.print("[bold yellow]Multiple code blocks found in the last response:[/bold yellow]")
      total_lines = len(last_content.splitlines())
      console.print(f"  [cyan]0.[/cyan] [bold]all[/bold] ({total_lines} lines) -> [dim]Full assistant response[/dim]")
      for i, (lang, content) in enumerate(blocks, 1):
        line_count = len(content.splitlines())
        lang_str = lang if lang else "text"
        preview = content.splitlines()[0] if content else ""
        if len(preview) > 50:
          preview = preview[:47] + "..."
        console.print(f"  [cyan]{i}.[/cyan] {lang_str} ({line_count} lines) -> [dim]{preview}[/dim]")
      console.print("Usage: /copy <block_index> (or /copy all)")
      return True

  code_content = selected_block[1]
  from chatty.utils import copy_to_clipboard
  if copy_to_clipboard(code_content):
    console.print(f"[bold green]Copied code block {selected_index} to clipboard.[/bold green]")
  else:
    console.print("[bold red]Failed to copy to clipboard. Please install a clipboard utility (e.g. xclip, xsel, or wl-copy).[/bold red]")
  return True


def cmd_write(session: Any, arg: str) -> bool:
  """Writes a code block or the full assistant response to a file."""
  arg = arg.strip()
  if not arg:
    console.print("[bold red]Error: Usage: /write <file_path> [block_index|all][/bold red]")
    return True

  parts = arg.split()
  target = None

  if len(parts) > 1:
    last_part = parts[-1].lower()
    if last_part in ("all", "full", "raw", "response", "0"):
      target = "all"
      file_path = " ".join(parts[:-1])
    elif last_part.isdigit():
      target = int(last_part)
      file_path = " ".join(parts[:-1])
    else:
      file_path = " ".join(parts)
  else:
    file_path = " ".join(parts)

  assistant_msgs = [m for m in session.messages if m.get("role") == "assistant" and m.get("content")]
  if not assistant_msgs:
    console.print("[bold red]No assistant response found in this session yet.[/bold red]")
    return True

  last_content = assistant_msgs[-1]["content"]

  import re
  blocks = re.findall(r"```(\w*)\r?\n(.*?)\r?\n```", last_content, re.DOTALL)

  if target == "all":
    save_content = last_content
    save_desc = "full assistant response"
  elif not blocks:
    save_content = last_content
    save_desc = "full assistant response (no code blocks found)"
  elif isinstance(target, int):
    if target == 0:
      save_content = last_content
      save_desc = "full assistant response"
    elif 1 <= target <= len(blocks):
      save_content = blocks[target - 1][1]
      save_desc = f"code block {target}"
    else:
      console.print(f"[bold red]Error: Invalid code block index {target}. Choose between 1 and {len(blocks)} (or 'all').[/bold red]")
      return True
  else:
    if len(blocks) == 1:
      save_content = blocks[0][1]
      save_desc = "code block 1"
    else:
      # Multiple blocks, show list
      console.print("[bold yellow]Multiple code blocks found. Please specify which block to write:[/bold yellow]")
      total_lines = len(last_content.splitlines())
      console.print(f"  [cyan]0.[/cyan] [bold]all[/bold] ({total_lines} lines) -> [dim]Full assistant response[/dim]")
      for i, (lang, content) in enumerate(blocks, 1):
        line_count = len(content.splitlines())
        lang_str = lang if lang else "text"
        preview = content.splitlines()[0] if content else ""
        if len(preview) > 50:
          preview = preview[:47] + "..."
        console.print(f"  [cyan]{i}.[/cyan] {lang_str} ({line_count} lines) -> [dim]{preview}[/dim]")
      console.print(f"Usage: /write {file_path} <block_index> (or /write {file_path} all)")
      return True

  import os

  file_path = os.path.expanduser(file_path)
  if not os.path.isabs(file_path):
    file_path = os.path.join(session.sandbox, file_path)

  try:
    dir_name = os.path.dirname(file_path)
    if dir_name:
      os.makedirs(dir_name, exist_ok=True)
    with open(file_path, "w", encoding="utf-8") as f:
      f.write(save_content)
    console.print(f"[bold green]Saved {save_desc} to '{file_path}'.[/bold green]")
  except Exception as e:
    console.print(f"[bold red]Error saving code block: {str(e)}[/bold red]")
  return True


def cmd_save_response(session: Any, arg: str) -> bool:
  """Saves the entire last assistant response (markdown) to a file."""
  arg = arg.strip()
  if not arg:
    console.print("[bold red]Error: Usage: /save_response <file_path>[/bold red]")
    return True
  return cmd_write(session, f"{arg} all")


def cmd_show(session: Any, arg: str) -> bool:
  """Reads a Markdown file and renders it beautifully inside Chatty using rich."""
  file_path = arg.strip()
  if not file_path:
    console.print("[bold red]Error: Usage: /show <file_path>[/bold red]")
    return True

  import os

  file_path = os.path.expanduser(file_path)
  if not os.path.isabs(file_path):
    file_path = os.path.join(session.sandbox, file_path)
  file_path = os.path.realpath(file_path)

  if not os.path.exists(file_path):
    console.print(f"[bold red]Error: File '{file_path}' does not exist.[/bold red]")
    return True

  if os.path.isdir(file_path):
    console.print(f"[bold red]Error: '{file_path}' is a directory.[/bold red]")
    return True

  try:
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
      content = f.read()

    _, ext = os.path.splitext(file_path.lower())
    if ext in [".md", ".markdown"]:
      from rich.markdown import Markdown

      console.print(Markdown(content))
    else:
      from rich.syntax import Syntax

      lexer = Syntax.guess_lexer(file_path)
      syntax = Syntax(content, lexer=lexer, line_numbers=True, theme="monokai")
      console.print(syntax)
  except Exception as e:
    console.print(f"[bold red]Error reading file: {str(e)}[/bold red]")
  return True


def cmd_view(session: Any, arg: str) -> bool:
  """Opens a file (image, SVG, PDF, CAD model, etc.) in the user's default desktop application."""
  from chatty.utils import open_in_desktop_viewer

  file_path = arg.strip()
  if not file_path:
    console.print("[bold red]Usage: /view <file_path>[/bold red]")
    return True

  file_path = os.path.expanduser(file_path)
  resolved_path = None

  # Try relative to sandbox
  sandbox_path = os.path.realpath(os.path.join(session.sandbox, file_path))
  if os.path.exists(sandbox_path) and os.path.isfile(sandbox_path):
    resolved_path = sandbox_path
  # Try relative to current working directory or absolute
  elif os.path.exists(file_path) and os.path.isfile(file_path):
    resolved_path = os.path.realpath(file_path)

  if not resolved_path:
    console.print(f"[bold red]Error: File '{file_path}' does not exist or is a directory.[/bold red]")
    return True

  success, msg = open_in_desktop_viewer(resolved_path)
  if success:
    console.print(f"[bold green]{msg}[/bold green]")
  else:
    console.print(f"[bold red]Error: {msg}[/bold red]")

  return True


def cmd_attach(session: Any, arg: str) -> bool:
  """Stages a file (PDF, image, SVG) as a multimodal attachment for subsequent prompts."""
  import shlex
  from chatty.attachments import stage_attachment

  arg = arg.strip()
  if not arg:
    console.print("[bold red]Usage: /attach <file_path> [--pages <spec>][/bold red]")
    console.print("[dim]Supported formats: .pdf, .png, .jpg, .jpeg, .webp, .bmp, .svg[/dim]")
    return True

  if arg in ("clear", "reset"):
    if hasattr(session, "staged_attachments"):
      session.staged_attachments.clear()
    console.print("[bold yellow]Cleared staged attachments.[/bold yellow]")
    return True

  if arg in ("list", "ls"):
    staged = getattr(session, "staged_attachments", None)
    if not staged:
      console.print("[yellow]No attachments currently staged.[/yellow]")
    else:
      console.print(f"[bold cyan]Staged Attachments ({len(staged)}):[/bold cyan]")
      for idx, att in enumerate(staged, 1):
        pages_info = f" (pages: {att.page_numbers})" if att.media_type == "pdf" else ""
        vision_info = f" [{len(att.images)} image(s)]" if att.images else " [no vision image]"
        console.print(f"  {idx}. [bold green]{att.filename}[/bold green] ({att.media_type}){pages_info}{vision_info}")
    return True

  try:
    parts = shlex.split(arg)
  except ValueError as ve:
    console.print(f"[bold red]Error parsing command arguments: {ve}[/bold red]")
    return True

  target_path = None
  pages_spec = None
  idx = 0
  while idx < len(parts):
    if parts[idx] == "--pages" and idx + 1 < len(parts):
      pages_spec = parts[idx + 1]
      idx += 2
    else:
      if target_path is None:
        target_path = parts[idx]
      idx += 1

  if not target_path:
    console.print("[bold red]Usage: /attach <file_path> [--pages <spec>][/bold red]")
    return True

  target_path = os.path.expanduser(target_path)
  resolved_path = None

  # Try relative to sandbox
  sandbox_path = os.path.realpath(os.path.join(session.sandbox, target_path))
  if os.path.exists(sandbox_path) and os.path.isfile(sandbox_path):
    resolved_path = sandbox_path
  # Try relative to current working directory or absolute
  elif os.path.exists(target_path) and os.path.isfile(target_path):
    resolved_path = os.path.realpath(target_path)

  if not resolved_path:
    console.print(f"[bold red]Error: File '{target_path}' does not exist or is not a file.[/bold red]")
    return True

  attachment, err = stage_attachment(session.sandbox, resolved_path, pages_spec=pages_spec)
  if err:
    console.print(f"[bold red]Error attaching file: {err}[/bold red]")
    return True

  if not hasattr(session, "staged_attachments"):
    session.staged_attachments = []
  session.staged_attachments.append(attachment)

  pages_info = f" (pages: {attachment.page_numbers})" if attachment.media_type == "pdf" else ""
  console.print(f"[bold green]Successfully staged attachment:[/bold green] [cyan]{attachment.filename}[/cyan]{pages_info}")

  if attachment.warning:
    console.print(f"[bold yellow]Notice:[/bold yellow] {attachment.warning}")
  elif attachment.images:
    console.print(f"[dim]• {len(attachment.images)} image(s) prepared for vision models.[/dim]")

  return True


def cmd_find_symbol(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    console.print("[bold red]Error: Please specify a symbol name to search for.[/bold red]")
    return True
  from chatty.tools.code_intel import SymbolExtractor
  lsp_client = getattr(session, "lsp_client", None)
  extractor = SymbolExtractor(session.sandbox, lsp_client)
  matches = extractor.find_symbol(arg)
  if not matches:
    console.print(f"[yellow]No matches found for symbol '{arg}'.[/yellow]")
    return True
  console.print(f"[bold green]Found {len(matches)} match(es) for symbol '{arg}':[/bold green]")
  for match in matches:
    parent_part = f" (in Class {match['parent']})" if match.get("parent") else ""
    console.print(f"  - [cyan]{match['path']}:{match['line']}[/cyan] ({match['type']}{parent_part})")
  return True


def cmd_repo_map(session: Any, arg: str) -> bool:
  arg = arg.strip().lower()
  refresh = arg in ("refresh", "-r", "--refresh", "reload")
  repo_map = session.get_repo_map(refresh=refresh)
  if not repo_map:
    console.print("[yellow]Repository map is empty or no source files found.[/yellow]")
    return True
  from rich.panel import Panel
  console.print(Panel(repo_map, title="[bold cyan]Repository Map (Tree-Sitter / PageRank)[/bold cyan]", border_style="cyan"))
  return True


def cmd_discover(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    console.print("[bold red]Error: Please specify a task or topic to discover context for.[/bold red]")
    console.print("Usage: /discover <task description>")
    return True
  from chatty.discovery import run_discovery
  dossier = run_discovery(session, arg)
  if not dossier:
    console.print("[yellow]Discovery agent finished without returning context.[/yellow]")
    return True
  from rich.panel import Panel
  from rich.markdown import Markdown
  console.print(Panel(Markdown(dossier), title=f"[bold cyan]🔍 Discovery Dossier: {arg}[/bold cyan]", border_style="cyan"))

  session.messages.append({
    "role": "user",
    "content": f"[Context gathered by Discovery Agent for task: '{arg}']:\n\n{dossier}"
  })
  session.messages.append({
    "role": "assistant",
    "content": f"Understood. I have reviewed the discovered context for '{arg}'. How would you like to proceed?"
  })
  console.print("[bold green]Dossier loaded into active conversation context.[/bold green]")
  return True


def cmd_web_research(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    console.print("[bold red]Error: Please specify a query or topic to research.[/bold red]")
    console.print("Usage: /research <topic or query>")
    return True
  from chatty.discovery import run_web_research
  briefing = run_web_research(session, arg)
  if not briefing:
    console.print("[yellow]Web research agent finished without returning results.[/yellow]")
    return True
  from rich.panel import Panel
  from rich.markdown import Markdown
  console.print(Panel(Markdown(briefing), title=f"[bold cyan]🌐 Web Research Briefing: {arg}[/bold cyan]", border_style="cyan"))

  session.messages.append({
    "role": "user",
    "content": f"[Technical Briefing gathered by Web Research Agent for: '{arg}']:\n\n{briefing}"
  })
  session.messages.append({
    "role": "assistant",
    "content": f"Understood. I have reviewed the web research briefing for '{arg}'. How would you like to proceed?"
  })
  console.print("[bold green]Research briefing loaded into active conversation context.[/bold green]")
  return True


def cmd_roundtable(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    console.print("[bold red]Error: Please specify a topic, question, or architecture problem for the round table to deliberate.[/bold red]")
    console.print("Usage: /roundtable <question or problem description>")
    return True

  synthesis = session.run_roundtable(arg)
  if not synthesis:
    console.print("[yellow]Round table completed without returning a synthesis.[/yellow]")
    return True

  from rich.markdown import Markdown
  console.print(Panel(
    Markdown(synthesis),
    title="[bold green]🏛️ Round Table Consensus[/bold green]",
    border_style="green"
  ))

  session.messages.append({
    "role": "user",
    "content": f"[Round Table Consensus for: '{arg}']:\n\n{synthesis}"
  })
  session.messages.append({
    "role": "assistant",
    "content": f"Understood. I have reviewed the round table consensus for '{arg}'. How would you like to proceed with the implementation?"
  })
  console.print("[bold green]Consensus loaded into active conversation context.[/bold green]")
  return True


def cmd_roundtable_models(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    models = session.get_roundtable_models()
    if models:
      console.print(f"Current round table panel models: [bold cyan]{', '.join(models)}[/bold cyan]")
    else:
      console.print("No round table panel models configured (defaults to active session model).")
    return True

  new_models = [m.strip() for m in arg.split(",") if m.strip()]
  session.roundtable_models = new_models
  console.print(f"Switched round table panel models to: [bold green]{', '.join(new_models)}[/bold green]")
  return True


def cmd_roundtable_moderator(session: Any, arg: str) -> bool:
  arg = arg.strip()
  if not arg:
    mod = session.get_roundtable_moderator()
    if mod:
      console.print(f"Current round table moderator: [bold cyan]{mod}[/bold cyan]")
    else:
      console.print(f"Round table moderator not configured (defaulting to active model: [bold cyan]{session.model}[/bold cyan]).")
    return True

  session.roundtable_moderator = arg
  console.print(f"Switched round table moderator to: [bold green]{arg}[/bold green]")
  return True


def cmd_roundtable_log(session: Any, arg: str) -> bool:
  from chatty.project_config import get_project_chatty_dir
  chatty_dir = get_project_chatty_dir(getattr(session, "sandbox", None))
  if not chatty_dir:
    console.print("[yellow]No .chatty directory found in this project.[/yellow]")
    return True

  log_path = os.path.join(chatty_dir, "roundtable_last.md")
  if not os.path.isfile(log_path):
    console.print("[yellow]No previous round table audit log found at .chatty/roundtable_last.md.[/yellow]")
    return True

  try:
    with open(log_path, "r", encoding="utf-8") as f:
      content = f.read()
    from rich.markdown import Markdown
    console.print(Markdown(content))
  except Exception as e:
    console.print(f"[bold red]Error reading round table audit log: {e}[/bold red]")
  return True


def cmd_docker(session: Any, arg: str) -> bool:
  if not hasattr(session, "backend") or session.backend.get_name() != "docker":
    backend_name = session.backend.get_name() if hasattr(session, "backend") else "none"
    console.print(f"[bold red]Error: Docker companion container is not active in this session (current backend: '{backend_name}').[/bold red]")
    return True

  backend = session.backend
  arg = arg.strip()

  if arg in ("reset", "--reset"):
    console.print(f"[yellow]Resetting companion container '{backend.container_name}'...[/yellow]")
    try:
      backend.reset_container()
      console.print(f"[bold green]Companion container '{backend.container_name}' reset successfully.[/bold green]")
    except Exception as e:
      console.print(f"[bold red]Error resetting companion container: {e}[/bold red]")
    return True

  if arg == "commit" or arg.startswith("commit "):
    parts = arg.split(maxsplit=1)
    target_tag = parts[1].strip() if len(parts) > 1 else backend.image
    console.print(f"[yellow]Cleaning caches and committing container state to image '{target_tag}'...[/yellow]")
    if hasattr(backend, "scrub_container_caches"):
      backend.scrub_container_caches()
    import subprocess
    res = subprocess.run(
      [backend.docker_bin, "commit", backend.container_name, target_tag],
      capture_output=True,
      text=True,
      env=backend._get_docker_env()
    )
    if res.returncode == 0:
      if hasattr(backend, "prune_dangling_images"):
        backend.prune_dangling_images()
      console.print(f"[bold green]Successfully saved container filesystem to image '{target_tag}'.[/bold green]")
    else:
      console.print(f"[bold red]Failed to commit container: {res.stderr}[/bold red]")
    return True

  if hasattr(backend, "ensure_running"):
    try:
      backend.ensure_running()
    except Exception as e:
      console.print(f"[bold red]Error starting Docker companion container '{backend.container_name}': {e}[/bold red]")
      return True

  if not getattr(backend, "is_running", False):
    console.print(f"[bold red]Error: Docker companion container '{backend.container_name}' is not currently running.[/bold red]")
    return True

  if not arg:
    pers_str = "Yes (persistent per workspace)" if getattr(backend, "persistent", False) else "No (ephemeral)"
    proxy_info = ""
    if getattr(backend, "auth_proxy", None) and getattr(backend.auth_proxy, "is_running", False):
      proxy_env = backend.auth_proxy.get_container_env()
      rw_filter = getattr(backend.auth_proxy, "rw_filter", None)
      rw_patterns = getattr(rw_filter, "patterns", []) if rw_filter else []
      rw_str = "; ".join(rw_patterns) if rw_patterns else "None (Read-Only)"
      proxy_info = f"[bold cyan]Auth Proxy:[/bold cyan] Active on port {backend.auth_proxy.port} (RW: {rw_str})\n"
      for k, v in proxy_env.items():
        proxy_info += f"  [dim]• {k}={v}[/dim]\n"
      proxy_info += "\n"

    console.print(Panel(
      f"[bold cyan]Container:[/bold cyan] {backend.container_name}\n"
      f"[bold cyan]Image:[/bold cyan] {backend.image}\n"
      f"[bold cyan]Status:[/bold cyan] [bold green]Running[/bold green]\n"
      f"[bold cyan]Persistent:[/bold cyan] {pers_str}\n"
      f"[bold cyan]Workspace:[/bold cyan] {backend.container_workspace} ({backend.host_sandbox})\n"
      f"[bold cyan]Docker Host:[/bold cyan] {backend.docker_host or 'default (local socket)'}\n"
      + (f"[bold cyan]Docker Network:[/bold cyan] {backend.docker_network}\n" if getattr(backend, "docker_network", None) else "")
      + f"{proxy_info}"
      f"[dim]Usage: /docker <command> (or /container <command>)[/dim]\n"
      f"[dim]Example: /docker pytest[/dim]\n"
      f"[dim]Example: /docker sudo apt update[/dim]\n"
      f"[dim]Example: /docker commit (save installed apt/pip packages into image)[/dim]\n"
      f"[dim]Example: /docker reset (drops and recreates the container)[/dim]\n"
      f"[dim]Example: /docker bash[/dim]",
      title="[bold cyan]Docker Companion Container[/bold cyan]",
      border_style="cyan"
    ))
    return True

  import subprocess
  import sys

  is_tty = sys.stdin.isatty() and sys.stdout.isatty()
  docker_cmd = [
    backend.docker_bin, "exec",
    "-it" if is_tty else "-i",
    "-w", backend.container_workspace,
  ]
  if getattr(backend, "auth_proxy", None) and getattr(backend.auth_proxy, "is_running", False):
    for env_k, env_v in backend.auth_proxy.get_container_env().items():
      docker_cmd.extend(["-e", f"{env_k}={env_v}"])
  docker_cmd.extend([
    backend.container_name,
    "/bin/sh", "-c", arg
  ])
  console.print(f"[dim]Running in container '{backend.container_name}': {arg}[/dim]\n")
  try:
    res = subprocess.run(docker_cmd, env=backend._get_docker_env())
    if res.returncode != 0:
      console.print(f"\n[bold red]Container command exited with code {res.returncode}[/bold red]")
  except KeyboardInterrupt:
    console.print("\n[yellow]Command interrupted by user.[/yellow]")
  except Exception as e:
    console.print(f"[bold red]Error executing command in container: {e}[/bold red]")
  return True


def cmd_auto_approve(session: Any, arg: str) -> bool:
  arg = arg.strip().lower()
  if not arg:
    new_state = not getattr(session, "auto_approve", False)
  elif arg in ("on", "true", "1", "yes", "enable"):
    new_state = True
  elif arg in ("off", "false", "0", "no", "disable"):
    new_state = False
  else:
    console.print("[bold red]Usage: /auto_approve [on|off][/bold red]")
    return True

  session.auto_approve = new_state
  if hasattr(session, "config"):
    session.config.auto_approve = new_state

  state_str = "[bold green]Enabled[/bold green]" if new_state else "[bold yellow]Disabled (interactive review)[/bold yellow]"
  console.print(f"Auto-approve file changes: {state_str}")
  return True


def cmd_god_mode(session: Any, arg: str) -> bool:
  arg = arg.strip().lower()
  is_safe = session.is_safe_backend() if hasattr(session, "is_safe_backend") else False
  backend_name = session.backend.get_name() if hasattr(session, "backend") and session.backend else "local"

  if not arg:
    target_state = not getattr(session, "god_mode", False)
  elif arg in ("on", "true", "1", "yes", "enable"):
    target_state = True
  elif arg in ("off", "false", "0", "no", "disable"):
    target_state = False
  else:
    console.print("[bold red]Usage: /god_mode [on|off][/bold red]")
    return True

  if target_state and not is_safe:
    console.print(
      f"[bold red]Cannot enable God-mode:[/bold red] The current backend '{backend_name}' does not provide filesystem isolation. "
      "God-mode requires a safe sandbox (docker, bwrap, or landlock)."
    )
    return True

  session.god_mode = target_state
  if hasattr(session, "config"):
    session.config.god_mode = target_state

  if target_state:
    console.print(f"[bold green]God-mode enabled.[/bold green] All Python AST checks are bypassed inside [cyan]{backend_name}[/cyan] sandbox.")
  else:
    console.print("[bold yellow]God-mode disabled.[/bold yellow] Python AST checks and whitelisting restored.")
  return True


def cmd_mcp(session: Any, arg: str) -> bool:
  arg = arg.strip().lower()
  manager = getattr(session, "mcp_manager", None)

  if arg in ("reload", "refresh", "restart"):
    if manager:
      console.print("[dim]Reloading MCP configurations and reconnecting servers...[/dim]")
      manager.reload()
      console.print("[bold green]MCP servers reloaded.[/bold green]")
    else:
      console.print("[yellow]MCP is not enabled for this session.[/yellow]")
    return True

  if not manager or not manager.clients:
    console.print("[yellow]No MCP servers connected.[/yellow]")
    console.print("Configure servers by adding an 'mcpServers' object to '.chatty/mcp.json' or use '--mcp-config <path>'.")
    return True

  from rich.table import Table
  table = Table(title="Model Context Protocol (MCP) Servers", show_header=True, header_style="bold magenta")
  table.add_column("Server", style="bold cyan")
  table.add_column("Command", style="white")
  table.add_column("Status", style="green")
  table.add_column("Tools", style="yellow")

  for status in manager.get_servers_status():
    s_name = status["name"]
    cmd_str = f"{status['command']} {' '.join(status['args'])}".strip()
    is_conn = status["connected"]
    status_str = "[bold green]Connected[/bold green]" if is_conn else f"[bold red]Failed: {status['error'] or 'Disconnected'}[/bold red]"
    tools_list = ", ".join(status["tools"]) if status["tools"] else "[dim]None[/dim]"
    table.add_row(s_name, cmd_str, status_str, tools_list)

  console.print(table)
  return True


def cmd_task(session: Any, arg: str) -> bool:
  parts = arg.strip().split()
  subcmd = parts[0].lower() if parts else "list"

  if subcmd in ("list", "ls", "ps"):
    tasks = getattr(session, "background_commands", {})
    if not tasks:
      console.print("[yellow]No background tasks currently tracked.[/yellow]")
      return True

    from rich.table import Table
    table = Table(title="Background Tasks", show_header=True, header_style="bold magenta")
    table.add_column("Task ID", style="bold cyan")
    table.add_column("PID", style="white")
    table.add_column("Status", style="green")
    table.add_column("Resources", style="yellow")
    table.add_column("Command", style="white")

    for task_id, task in tasks.items():
      proc = task.get("proc")
      status = task.get("status")
      if status is None and proc:
        status = proc.poll()
        if status is not None:
          task["status"] = status

      pid_str = str(getattr(proc, "pid", "-")) if proc else "-"
      if status is None:
        status_str = "[bold green]Running[/bold green]"
        res = session._format_pgroup_resources(getattr(proc, "pid", None)) if hasattr(session, "_format_pgroup_resources") else ""
        res_str = res if res else "-"
      elif status == 0:
        status_str = "[bold cyan]Exited (0)[/bold cyan]"
        res_str = "-"
      else:
        status_str = f"[bold red]Exited ({status})[/bold red]"
        res_str = "-"

      cmd_preview = task.get("command", "")
      if len(cmd_preview) > 60:
        cmd_preview = cmd_preview[:57] + "..."

      table.add_row(task_id, pid_str, status_str, res_str, cmd_preview)

    console.print(table)
    return True

  if subcmd in ("show", "peek", "cat", "view", "output") or subcmd.startswith("task_"):
    if subcmd.startswith("task_"):
      task_id = parts[0]
      tail_lines = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    else:
      if len(parts) < 2:
        console.print("[bold red]Usage: /task show <task_id> [tail_lines][/bold red]")
        return True
      task_id = parts[1]
      tail_lines = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None

    tasks = getattr(session, "background_commands", {})
    task = tasks.get(task_id)
    if not task:
      console.print(f"[bold red]Error: Task ID '{task_id}' not found.[/bold red]")
      return True

    proc = task.get("proc")
    status = task.get("status")
    if status is None and proc:
      status = proc.poll()
      if status is not None:
        task["status"] = status

    if status is None:
      res = session._format_pgroup_resources(getattr(proc, "pid", None)) if hasattr(session, "_format_pgroup_resources") else ""
      status_desc = "[bold green]Running[/bold green]" + (f" ({res})" if res else "")
    elif status == 0:
      status_desc = "[bold cyan]Exited (0)[/bold cyan]"
    else:
      status_desc = f"[bold red]Exited ({status})[/bold red]"

    console.print(f"[bold cyan]Task ID:[/bold cyan] {task_id}  [bold cyan]Status:[/bold cyan] {status_desc}")
    console.print(f"[bold cyan]Command:[/bold cyan] {task.get('command', '')}\n")

    stdout_path = task.get("stdout_path")
    stderr_path = task.get("stderr_path")
    stdout_content = ""
    stderr_content = ""
    if stdout_path and os.path.exists(stdout_path):
      try:
        with open(stdout_path, "r", errors="replace") as f:
          stdout_content = f.read()
      except Exception as e:
        stdout_content = f"Error reading stdout: {e}"
    if stderr_path and os.path.exists(stderr_path):
      try:
        with open(stderr_path, "r", errors="replace") as f:
          stderr_content = f.read()
      except Exception as e:
        stderr_content = f"Error reading stderr: {e}"

    if tail_lines:
      if stdout_content:
        lines = stdout_content.splitlines()
        stdout_content = "\n".join(lines[-tail_lines:])
      if stderr_content:
        lines = stderr_content.splitlines()
        stderr_content = "\n".join(lines[-tail_lines:])

    if stdout_content:
      console.print(Panel(stdout_content, title="[bold green]Stdout[/bold green]", border_style="green"))
    if stderr_content:
      console.print(Panel(stderr_content, title="[bold red]Stderr[/bold red]", border_style="red"))
    if not stdout_content and not stderr_content:
      console.print("[dim](No output generated yet)[/dim]")
    return True

  if subcmd in ("kill", "stop", "terminate"):
    if len(parts) < 2:
      console.print("[bold red]Usage: /task kill <task_id>[/bold red]")
      return True
    task_id = parts[1]
    res = session.tool_kill_process(task_id)
    if "Successfully" in res:
      console.print(f"[bold green]{res}[/bold green]")
    elif "Error" in res:
      console.print(f"[bold red]{res}[/bold red]")
    else:
      console.print(f"[yellow]{res}[/yellow]")
    return True

  console.print(
    "[bold cyan]Usage:[/bold cyan] /task [list|show|kill] [args]\n"
    "  [cyan]/task (or /task list)[/cyan]       List all background tasks\n"
    "  [cyan]/task show <task_id> [N][/cyan]     Show output and status of a task (optional last N lines)\n"
    "  [cyan]/task kill <task_id>[/cyan]         Terminate a background task\n"
    "  [dim]Shortcut: '/task task_1' shows task_1 output[/dim]"
  )
  return True


def cmd_bwrap(session: Any, arg: str) -> bool:
  if not hasattr(session, "backend") or session.backend.get_name() != "bwrap":
    backend_name = session.backend.get_name() if hasattr(session, "backend") else "none"
    console.print(f"[bold red]Error: Bubblewrap backend is not active in this session (current backend: '{backend_name}').[/bold red]")
    return True

  backend = session.backend
  arg = arg.strip()

  if arg in ("reset", "--reset"):
    console.print("[yellow]Resetting Bubblewrap sandbox writable state (<sandbox>/.chatty/sbox/)...[/yellow]")
    try:
      backend.reset_sandbox()
      console.print("[bold green]Bubblewrap sandbox writable mounts reset successfully.[/bold green]")
    except Exception as e:
      console.print(f"[bold red]Error resetting Bubblewrap sandbox: {e}[/bold red]")
    return True

  if arg in ("status", "--status") or not arg:
    try:
      status = backend.get_status()
      sbox_dir = status.get("sbox_dir", "")
      home_bytes = status.get("home_bytes", 0)
      home_files = status.get("home_files", 0)
      upper_bytes = status.get("upper_bytes", 0)
      upper_files = status.get("upper_files", 0)
      total_bytes = status.get("total_bytes", 0)
      total_files = status.get("total_files", 0)
      overlay_active = getattr(backend, "enable_overlay", True)

      def _fmt_size(b: int) -> str:
        val = float(b)
        for unit in ["B", "KB", "MB", "GB"]:
          if val < 1024.0:
            return f"{val:.1f} {unit}"
          val /= 1024.0
        return f"{val:.1f} TB"

      msg = (
        f"[bold cyan]Bubblewrap Sandbox Status:[/bold cyan]\n"
        f"  • Containment Dir: [green]{sbox_dir}[/green]\n"
        f"  • OverlayFS on /usr: [yellow]{'Active' if overlay_active else 'Disabled'}[/yellow]\n"
        f"  • Isolated $HOME: {_fmt_size(home_bytes)} ({home_files} files)\n"
        f"  • /usr Upper Layer: {_fmt_size(upper_bytes)} ({upper_files} files)\n"
        f"  • Total Persistent Size: [bold]{_fmt_size(total_bytes)}[/bold] ({total_files} files)\n\n"
        f"Commands:\n"
        f"  • [yellow]/bwrap reset[/yellow] - Nuke and recreate all writable mounts"
      )
      console.print(msg)
    except Exception as e:
      console.print(f"[bold red]Error retrieving Bubblewrap sandbox status: {e}[/bold red]")
    return True

  console.print(f"[bold red]Unknown /bwrap option '{arg}'. Valid options: '/bwrap status', '/bwrap reset'.[/bold red]")
  return True


COMMANDS: Dict[str, Callable[[Any, str], bool]] = {
  "/exit": cmd_exit,
  "/quit": cmd_exit,
  "/clear": cmd_clear,
  "/reset": cmd_clear,
  "/compress": cmd_compress,
  "/help": cmd_help,
  "/status": cmd_status,
  "/tool_stats": cmd_tool_stats,
  "/provider": cmd_provider,
  "/model": cmd_model,
  "/models": cmd_models,
  "/oracle": cmd_oracle,
  "/roundtable": cmd_roundtable,
  "/deliberate": cmd_roundtable,
  "/roundtable_models": cmd_roundtable_models,
  "/roundtable_moderator": cmd_roundtable_moderator,
  "/roundtable_log": cmd_roundtable_log,
  "/discover": cmd_discover,
  "/discovery_model": cmd_discovery_model,
  "/discover_model": cmd_discovery_model,
  "/research": cmd_web_research,
  "/web_research": cmd_web_research,
  "/sandbox": cmd_sandbox,
  "/context": cmd_context,
  "/loops": cmd_loops,
  "/api_key": cmd_api_key,
  "/system": cmd_system,
  "/load": cmd_load,
  "/save": cmd_save,
  "/save_session": cmd_save,
  "/load_session": cmd_load_session,
  "/list_sessions": cmd_list_sessions,
  "/sessions": cmd_list_sessions,
  "/tools": cmd_tools,
  "/find_symbol": cmd_find_symbol,
  "/repo_map": cmd_repo_map,
  "/map": cmd_repo_map,
  "/skill": cmd_skill,
  "/history": cmd_history,
  "/undo": cmd_undo,
  "/pop": cmd_pop,
  "/whitelist": cmd_whitelist,
  "/permissions": cmd_whitelist,
  "/config": cmd_config,
  "/auto_approve": cmd_auto_approve,
  "/autoapprove": cmd_auto_approve,
  "/god_mode": cmd_god_mode,
  "/godmode": cmd_god_mode,
  "/mcp": cmd_mcp,
  "/backups": cmd_backups,
  "/restore": cmd_restore,
  "/copy": cmd_copy,
  "/clip": cmd_copy,
  "/write": cmd_write,
  "/save_code": cmd_write,
  "/save_response": cmd_save_response,
  "/save_reply": cmd_save_response,
  "/show": cmd_show,
  "/view": cmd_view,
  "/open": cmd_view,
  "/attach": cmd_attach,
  "/upload": cmd_attach,
  "/docker": cmd_docker,
  "/container": cmd_docker,
  "/dexec": cmd_docker,
  "/bwrap": cmd_bwrap,
  "/bubblewrap": cmd_bwrap,
  "/task": cmd_task,
  "/tasks": cmd_task,
}


