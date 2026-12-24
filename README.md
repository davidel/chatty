# Chatty

<p align="center">
  <img src="https://raw.githubusercontent.com/davidel/chatty/main/assets/LOGO.png" alt="Chatty" width="600">
</p>

[![CI](https://github.com/davidel/chatty/actions/workflows/ci.yml/badge.svg)](https://github.com/davidel/chatty/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org)
[![PyPI version](https://img.shields.io/pypi/v/chatty-agent.svg)](https://pypi.org/project/chatty-agent/)

An advanced AI Chatbot CLI with a rich terminal interface, sandboxed file system tools, multi-provider LLM support (Ollama, OpenRouter, and custom providers via LiteLLM), syntax verification, dynamic skills, and cost/token optimization.

Chatty provides a local terminal loop that allows an LLM agent to interact with your codebase and system tools in a safe, sandboxed directory. It utilizes `rich` and `prompt_toolkit` to deliver a premium user experience, complete with formatting, status indicators, and autocompletion.

---

## Features

- **Multi-Provider Flexibility**: Switch seamlessly between local Ollama instances, cloud-based OpenRouter endpoints, or any custom API provider (such as Anthropic, Chatty, DeepSeek, Groq, etc.) via LiteLLM integration.
- **Oracle Query Delegation**: Consult a more advanced oracle model dynamically during a session via the [ask_oracle](file:///tmp/chatty/src/chatty/tools/__init__.py#L668) tool or the `/oracle` slash command.
- **Multi-Model Round Table Deliberation**: Form a panel of expert models (e.g. local Ollama or budget OpenRouter models) to sequentially debate and refine architectural decisions and complex logic on named propositions ($P_1, P_2, \dots$) until consensus or explicit trade-offs are reached.
- **Sandboxed Execution Backends**: Restricts file modifications and commands strictly to a sandbox root (default `./sandbox`). Supports a companion Docker container for hermetic isolation, Bubblewrap unprivileged namespace sandboxing, Linux Landlock kernel-level filesystem sandboxing, and direct execution.
- **User-Space AST Validation**: Parses Python scripts executed via shell commands and blocks direct filesystem operations unless explicitly permitted or whitelisted by the user.
- **Interactive UI**: Status bars showing the provider, active model, token counter, active loop count, and sandbox directory path. Autocomplete and multiline inputs are fully integrated.
- **Slash Commands**: Modify settings dynamically mid-session, view tool metrics, or compress history to save tokens.
- **Dynamic & Static Skills**: Dynamically import system prompts and guidelines from external files or directories via keyword/tag triggers or statically on initialization.
- **Context Optimization**: Automates context truncation and history compression. Implements ephemeral `cache_control` tagging to maximize prompt caching efficiency for OpenRouter.
- **Google-Style Logging**: Standardized process tracking via custom `glog` styling.

---

## Installation & Setup

### Prerequisites
- Python 3.8 or higher.
- A running Ollama instance locally (optional, for local models).
- An OpenRouter API Key (optional, for remote models).

### Installation

Install directly from PyPI:

```bash
pip install chatty-agent
```

Alternatively, install from the local repository directory:

```bash
pip install .
```

### Developer Mode (Editable Install)
To develop or modify the codebase and have changes immediately visible without reinstalling:

```bash
pip install -e .
```

---

## CLI Usage & Arguments

Once installed, invoke the chatbot using the `chatty` command or via Python:

```bash
chatty [options]
# OR
python3 -m chatty [options]
```

### Full List of CLI Arguments

| Parameter | Short | Type | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `--provider` | `-p` | string | `ollama` | Backend provider to use (e.g., `ollama`, `openrouter`, `anthropic`, `chatty`, etc.). If omitted and `--url` is set, resolves automatically to the domain of the URL. |
| `--model` | `-m` | string | *Auto-resolved* | Model identifier(s) to load. Can be specified multiple times or as comma-separated values. Supports `@key=value:key2=value2` option suffixes (e.g., `model@reasoning=high:temp=0.2:max_tokens=4096`). The first becomes the active model. If omitted, reuses the saved model from `.chatty/config.json` (or migrated from `models.json`) if available. Otherwise, Ollama auto-detects first local model (falls back to `qwen2.5-coder:7b`) and OpenRouter dynamically defaults to the most popular free model (falls back to `google/gemini-2.5-flash:free`). Custom: required (no fallback). |
| `--oracle-model` | *None* | string | *None* | Model identifier to use as the oracle. If omitted, reuses the saved oracle model from `.chatty/config.json` if available. |
| `--context-size` | `-c` | integer | `8192` | Target context window length constraint in tokens. |
| `--sandbox` | `-s` | string | `./sandbox` | Path to the sandboxed folder. All writes and runs are jailed inside this directory. If neither Docker, Bubblewrap, nor Landlock is available and `--sandbox` is specified, Chatty aborts to prevent un-sandboxed execution unless `--backend none` is passed. |
| `--skills-path` | `-k` | string | *None* | Custom directory paths to scan for static/dynamic Skills (can be specified multiple times). |
| `--ondemand-skills-path` | `-o` | string | *None* | Custom directory paths to scan for on-demand Skills (can be specified multiple times). |
| `--whitelist` | `-w` | string | *None* | Add an out-of-sandbox path to the initial whitelist. Can end with `:ro` or `:rw` to set mode (defaults to `ro`). Can be specified multiple times. |
| `--static-skills` | *None* | flag | *Auto* | Load all skills statically into system instructions (defaults to `True` for OpenRouter, `False` for Ollama). |
| `--prompt-caching` | *None* | flag | `False` | Explicitly enable prompt caching for compatible models (adds `cache_control` tagging). |
| `--max-loops` | `-l` | integer | `20` | Maximum sequential tool executions allowed in a single user turn. |
| `--config-prompt` | `-f` | string | *None* | Path to a YAML or plain text file containing custom system prompt guidelines. |
| `--prompt-mode` | `-d` | string | `replace` | How to apply custom system prompt configuration (`replace` default prompt, or `integrate`/append to it). |
| `--api-key` | `-a` | string | *None* | Client API Key. Overrides `OPENROUTER_API_KEY`, `CUSTOM_API_KEY`, or `OPENAI_API_KEY` environment variables depending on the provider. |
| `--url` | `-u` | string | *None* | Custom Base URL override (required for custom providers; automatically resolves the provider name to the domain of the URL if `--provider` is not specified). |
| `--max-read-chars` | *None* | integer | `40000` | Maximum character limit when reading a text file to prevent context explosion. |
| `--max-grep-results`| *None* | integer | `100` | Limit on matching results returned from the regular expression search tool. |
| `--max-command-chars`|*None* | integer | `16000` | Maximum characters returned from stdout/stderr of executing commands. |
| `--max-history-tool-chars`|*None*| integer| `1000` | Token saving limit: compresses old/historical tool output messages to this size. |
| `--history-keep-messages`| *None*| integer| `4` | Number of recent messages to keep fully raw and uncompressed. |
| `--max-url-chars` | *None* | integer | `24000` | Limit on fetched website character outputs. |
| `--max-dir-items` | *None* | integer | `200` | Maximum number of directory items listed by directory explorer tool. |
| `--log-file` | *None* | string | `chatty.log` | File path where execution statements are logged. Set to `""` to disable. |
| `--log-level` | *None* | string | `info` | Logging verbosity (`debug`, `info`, `warning`, `error`). |
| `--headless` | *None* | flag | `False` | Run the chatbot in headless mode (no console printing or terminal interactive loop; implicitly enables `--auto-approve`). |
| `--auto-approve` | *None* | flag | `False` | Automatically approve file changes without interactive diff confirmation prompts. |
| `--max-thinking-chars` | *None* | integer | `12000` | Maximum internal thinking characters before prompting the user. |
| `--max-thinking-leeway-chars` | *None* | integer | `2000` | Leeway in characters beyond the maximum before hard-aborting or prompting. |
| `--api-delay` | *None* | float | `2.5` | Minimum delay in seconds between consecutive API requests. |
| `--api-timeout` | *None* | float | `90.0` | Timeout in seconds for API requests and streams. |
| `--oracle-timeout` | *None* | float | `180.0` | Timeout in seconds for oracle API requests and streams. |
| `--repo-map / --no-repo-map` | *None* | flag | `True` | Include a Tree-Sitter / PageRank repository map in the system prompt. |
| `--repo-map-tokens` | *None* | integer | `1024` | Target token budget for the repository map. |
| `--discovery-model` | *None* | string | *Auto-resolved* | Model identifier for the discovery/scout agent. If omitted, reuses the saved discovery model from `.chatty/config.json` if available; otherwise dynamically selects a fast, low-cost coding model on OpenRouter, a local coder model on Ollama, or falls back to the active model. |
| `--discovery-loops` | *None* | integer | `50` | Maximum tool execution loops allowed for the discovery agent. |
| `--roundtable-models` | `-rm` | string | *None* | Comma-separated model identifiers for the round table expert panel. If omitted, loads saved models from `.chatty/config.json` or falls back to active model. |
| `--roundtable-moderator` | *None* | string | *None* | Model identifier for the round table moderator. If omitted, loads saved moderator from `.chatty/config.json` or falls back to active model. |
| `--roundtable-timeout` | *None* | float | `120.0` | Timeout in seconds for round table expert API requests and streams. |
| `--backend` | `-B` | string | `auto` | Execution backend for shell commands: `auto` (default: Docker if available, else Bubblewrap/Landlock on Linux, else fails if `--sandbox` specified), `docker` (companion container), `bwrap` (Bubblewrap sandbox), `landlock` (Linux Landlock LSM), or `none` (direct host execution). |
| `--docker-image` | *None* | string | `chatty-sandbox:<user>` | Docker image tag to use for the companion container. |
| `--docker-base-image` | *None* | string | `debian:stable-slim` | Base image to use when building the companion container. |
| `--dockerfile` | *None* | string | *None* | Path to a custom Dockerfile to build and use for the companion container. |
| `--docker-build` | *None* | flag | `False` | Force building or rebuilding the Docker companion image on startup. |
| `--docker-reset` | *None* | flag | `False` | Reset (recreate) the Docker companion container for the current workspace. |
| `--docker-ephemeral` | *None* | flag | `False` | Run the companion container as ephemeral (destroy on session exit). |
| `--docker-host` | *None* | string | *None* | Custom Docker host endpoint (e.g. `tcp://127.0.0.1:2375` or `unix:///run/user/1000/docker.sock`). Overrides `DOCKER_HOST`. |
| `--docker-network` | *None* | string | *None* | Custom Docker network for the companion container (e.g. `chatty-ipv6` or `host`). |
| `--docker-auth-proxy / --no-docker-auth-proxy` | *None* | flag | `True` | Enable or disable host credential proxy for the companion container (safely injects credentials like `HF_TOKEN`, AWS SigV4, GCS, Cloudflare R2, etc. without exposing secrets to the LLM). |
| `--docker-auth-proxy-rw-urls / --rw-urls` | *None* | string | *None* | Semicolon-separated list of cloud storage URLs/buckets permitted for write/delete operations (e.g. `'s3://scratch;r2://artifacts/*;gs://staging'`). Defaults to `CHATTY_RW_URLS` environment variable. When omitted, all storage routes are strictly read-only. |
| `--bwrap-overlay / --no-bwrap-overlay` | *None* | flag | `True` | Enable or disable OverlayFS on `/usr` for the Bubblewrap sandbox. When disabled, `/usr` is mounted strictly read-only. |
| `--bwrap-reset` | *None* | flag | `False` | Reset (nuke and recreate) the Bubblewrap sandbox writable state directory (`<sandbox>/.chatty/sbox/`) on startup. |
| `--mcp-config` | *None* | string | *None* | Path to an MCP (Model Context Protocol) JSON configuration file. |
| `--mcp / --no-mcp` | *None* | flag | `True` | Enable or disable Model Context Protocol (MCP) server integration. |


---

## Custom OpenAI-Compatible & Multi-Provider Support

Chatty uses **LiteLLM** under the hood, meaning you can connect to any third-party cloud provider (like Anthropic or Chatty) or any OpenAI-compatible custom endpoint. 

### 1. OpenAI-Compatible Custom Endpoints
To connect to custom endpoints (like DeepSeek, Groq, Together AI, or local vLLM servers), specify `--url` and `--model` (along with `--api-key` if required). The provider name will automatically be resolved to the domain name of your URL:

```bash
# Run using DeepSeek V3 (automatically sets provider to 'api.deepseek.com')
chatty --url https://api.deepseek.com/v1 --api-key YOUR_DEEPSEEK_KEY --model deepseek-chat

# Run using Groq (automatically sets provider to 'api.groq.com')
chatty --url https://api.groq.com/openai/v1 --api-key YOUR_GROQ_KEY --model llama-3.3-70b-versatile

# Run using Together AI (automatically sets provider to 'api.together.xyz')
chatty --url https://api.together.xyz/v1 --api-key YOUR_TOGETHER_KEY --model Qwen/Qwen2.5-Coder-32B-Instruct
```

### 2. Native Multi-Provider Support via LiteLLM
You can also call other native providers supported by LiteLLM (such as Anthropic or Google Chatty) directly by specifying their provider name and model:

```bash
# Run using Anthropic Claude 3.5 Sonnet (expects ANTHROPIC_API_KEY env variable)
chatty --provider anthropic --model claude-3-5-sonnet

# Run using Google Chatty Pro (expects CHATTY_API_KEY env variable)
chatty --provider chatty --model chatty-2.5-pro
```

---

## Interactive Interface & Slash Commands

During a session, you can input direct queries to the model, or use **Slash Commands** to inspect/adjust configurations on the fly:

| Command | Expected Arguments | Description |
| :--- | :--- | :--- |
| `/help` | None | Displays a formatted usage table of all slash commands. |
| `/status` | None | Shows active session variables (provider, model, oracle, sandbox, tokens, loops, etc.). |
| `/tool_stats` | None | Renders execution statistics (call counts, failures, and breakdowns for tools and binaries). |
| `/provider` | `[name]` | View current provider or switch backend on the fly. Accepts standard or custom provider names (e.g., `ollama`, `openrouter`, `anthropic`, `chatty`, `api.deepseek.com`). |
| `/model` | `[ID\|name]` | View active model name or switch to another model by name or 1-based index/ID. |
| `/models` | `[add <name>\|remove <ID\|name>\|available [--refresh]\|search <query>\|info <ID\|name>]` | List, add, remove, search, or view details of LLM models. |
| `/oracle` | `[name]` | View active oracle model name or switch to another oracle model by name. |
| `/roundtable` / `/deliberate` | `<query>` | Summon multi-model expert round table to deliberate on an architectural problem or bug. |
| `/roundtable_models` | `[models]` | View or switch the models configured for the round table expert panel (comma-separated). |
| `/roundtable_moderator` | `[name]` | View or switch the model acting as the round table moderator. |
| `/roundtable_log` | None | Displays the formatted markdown audit log from the last round table deliberation. |
| `/discover` | `<task>` | Run discovery agent to scout codebase context for a given task. |
| `/discovery_model` / `/discover_model` | `[name]` | View or switch the model used for discovery agent. |
| `/research` / `/web_research` | `<query>` | Run web scout agent to research technical documentation, issues, or APIs online. |
| `/sandbox` | `[path]` | View sandbox path or change it. Instantly loads any skills found in the new sandbox. |
| `/whitelist` / `/permissions` | `[add <path> [ro\|rw] \| remove <path> \| clear]` | View or manage whitelisted out-of-sandbox paths. |
| `/skill` | `[NAME...\|clear]` | Load on-demand skill(s) or clear explicitly loaded ones. |
| `/context` | `[tokens]` | View or update target context memory window limit in tokens. |
| `/loops` | `[iterations]` | View or modify the limit of sequential agent loops allowed per turn. |
| `/api_key` | `[key]` | Configure your client token dynamically. |
| `/system` | `[text]` | Inspect or update the base system prompt instructions directly. |
| `/load` | `<path> [append\|replace]` | Read system instructions from a local YAML or text file, appending or replacing. |
| `/save` / `/save_session` | `<path>` | Save the whole status of the current conversation/session to a JSON file. |
| `/load_session` | `<path\|ID>` | Load a saved conversation/session status from a JSON file or cached session ID. |
| `/list_sessions` / `/sessions` | None | Lists cached auto-saved sessions in `.chatty/cache` with ID, timestamp, and size. |
| `/history` | `[N]` | Renders message records, estimated token counts, roles, and tool calls, or displays the N-th entry in full detail. |
| `/undo` | `[count]` | Reverts the last conversation turn(s), removing assistant responses, tool outputs, and the user prompt. |
| `/pop` | `<index>` | Truncates the conversation history by deleting all messages from the specified 1-based index onwards. |
| `/backups` | `<file_path>` | Lists all available timestamped backups for a given file. |
| `/restore` | `<file_path> [index_or_timestamp]` | Restores a file to a specific backup version (defaults to the latest). |
| `/tools` | None | Lists available sandboxed tools and their schema definitions. |
| `/find_symbol` | `<name>` | Search the global project-wide index for any symbol definition. |
| `/repo_map` / `/map` | `[refresh]` | Displays the Tree-Sitter / PageRank repository map. |
| `/config` | `[key=value]` | List, view, or change configuration parameters live (including `auto_approve=true\|false`). |
| `/auto_approve` | `[on\|off]` | Toggle or explicitly enable/disable interactive diff review before file modifications. |
| `/mcp` | `[list\|reload]` | Inspect status and tools of connected Model Context Protocol (MCP) servers, or reload server processes. |
| `/clear` / `/reset`| None | Clears conversational context history. |
| `/compress` | `[N]` | Directs the model to summarize current conversational state using a structured format, resets older history, and keeps N (default 4) recent messages intact. |
| `/copy` / `/clip` | `[index\|all]` | Copy a code block or the full AI response to the clipboard. |
| `/write` / `/save_code` | `<path> [index\|all]` | Write a code block or the full AI response to a file. |
| `/save_response` / `/save_reply` | `<path>` | Save the entire last AI response to a file. |
| `/show` | `<path>` | Read and render a Markdown file beautifully in the terminal. |
| `/docker` / `/container` | `[<command>\|commit [tag]\|reset]` | Inspect companion container status, execute commands inside the container, snapshot packages to an image (`commit`), or reset its state. |
| `/task` / `/tasks` | `[list\|show <task_id> [N]\|kill <task_id>]` | Manage background tasks (list active tasks, view stdout/stderr, or terminate). |
| `/exit` / `/quit` | None | Cleanly terminates background processes and exits Chatty. |

### Model Options (`@key=value:key2=value2` Syntax)

Any model string (in `--model`, `--oracle-model`, `--discovery-model`, `--roundtable-models`, `/model`, etc.) can append per-model options using `@` to separate the provider/model name from `:`-separated `key=value` options:

```bash
chatty --provider openrouter --model "anthropic/claude-sonnet-4@reasoning=high:temp=0.2:max_tokens=4096"
chatty --provider openai --model o3-mini@reasoning=medium
chatty --provider ollama --model qwen3:8b@reasoning=off:temp=0.1
```

Supported options:
- `reasoning`: `low`, `medium`, `high`, or `off` (translated per backend: OpenRouter `extra_body["reasoning"]` vs. standard `reasoning_effort` for other providers).
- `temp` / `temperature`: Sampling temperature (float).
- `max_tokens`: Maximum output tokens (integer).

### Model Discovery & Search Filters

When using OpenRouter or Ollama, you can discover, inspect, and filter available models:

```bash
# List available models
/models available [--refresh]

# Inspect detailed model specs
/models info <model_id_or_name>

# Multi-constraint search with AND logic
/models search cost<0.1 context>=1M ... qwen
```

The `/models search` command supports combining multiple conditions (all AND-ed together):
- **Cost / Pricing Filters**: `cost<0.1`, `cost<=0.5`, `cost>0.01`, `cost=0` (per 1M input tokens), `out_cost<0.5` (output tokens).
- **Context Length Filters**: `context>=1M`, `context>=128k`, `ctx>32k`, `context<=2M` (supports `k` and `m` multipliers).
- **Size Filters (Ollama)**: `size<5g`, `size<=10gb`, `size>1g` (supports `g`, `m`, `k` units).
- **Capabilities & Flags**: `cat:vision` / `is:vision`, `cat:free` / `is:free`.
- **Sorting Options**: `sort:cost`, `sort:context`, `sort:newest`, `sort:size`.
- **Text Keywords**: Model name/ID keywords (e.g. `qwen`, `coder`, `llama`).
- **Flexible Syntax**: Supports spaces around comparison operators (e.g. `cost < 0.1 context >= 1M`), optional commas, and chained conditions.

### Autonomous Scout Agents (Codebase Discovery & Web Research)

Chatty features an integrated **Scout Agent Engine** powered by a secondary, fast model (`--discovery-model`) that runs multi-turn investigation loops in an isolated, ephemeral context. This prevents exploratory tool calls, voluminous file dumps, and raw web pages from littering the main conversation history:

#### 1. Codebase Discovery Scout (`discover_context` / `/discover`)
Explores the workspace using read-only tools to gather precise context, target files, exact line ranges, symbol definitions, and architectural dependencies before code modifications begin:
- **Interactive Command**: Use `/discover <task>` to run reconnaissance interactively. The resulting dossier is rendered in the terminal and injected directly into conversational memory.
- **Autonomous LLM Tool**: The primary LLM can invoke `discover_context(task)` whenever it needs to survey the repository.
- **Code Intel & Repo Map**: Injects the active Tree-Sitter / PageRank repo map and recent file history into the scout prompt.
- **Strict Tool Whitelist**: Restricted strictly to inspection tools (`read_file`, `search_grep`, `locate_files`, `get_outline`, `find_symbol`, `get_file_info`, `fetch_url`). All write and execution tools are blocked.

#### 2. Web Research Scout (`web_research` / `/research`)
Autonomously searches the web, inspects documentation pages and GitHub issues, and extracts verified answers without bloating the main model's context window:
- **Interactive Command**: Use `/research <query>` (or `/web_research <query>`) to investigate documentation or error messages interactively.
- **Autonomous LLM Tool**: The primary LLM invokes `web_research(query)` instead of performing manual search/scraping iterations.
- **Technical Fidelity**: Enforces verbatim preservation of code snippets, exact type signatures, and library versions, along with source citations.
- **Strict Tool Whitelist**: Restricted to internet search and URL fetching tools (`search_web`, `fetch_url`).

#### Scout Configuration & Model Tiering
- **Configurable Scout Model**: Switch models anytime using `/discovery_model <model>` (with full Tab completion) or `--discovery-model <model>`.
- **Intelligent Provider Defaults**: Automatically selects a fast, low-cost coding model on OpenRouter (dynamically filtered by cost bounds and popularity) or a local model on Ollama, ensuring exploration does not burn expensive primary model tokens.
- **Configurable Turns**: Control maximum investigation iterations via `--discovery-loops <N>` (default: 50).

### Multi-Model Round Table Deliberation (`/roundtable` & `ask_roundtable`)

Different LLMs often provide wildly different answers to complex architectural or algorithmic questions. Smaller, cheaper models (e.g. 7B/8B local Ollama models or free/budget OpenRouter endpoints) frequently hallucinate edge cases or miss subtle requirements when operating in isolation. 

The **Round Table** engine coordinates an adversarial panel of models to progressively refine an answer by cross-checking each other's reasoning:

```
                      [ User Query / ask_roundtable ]
                                    │
                                    ▼
                        ┌───────────────────────┐
                        │    Moderator Model    │
                        │ (Initial Points P1-Pk)│
                        └───────────┬───────────┘
                                    │
    ┌───────────────────────────────┴───────────────────────────────┐
    ▼                                                               ▼
┌───────────────────────────────────────┐       ┌───────────────────────────────────────┐
│  Expert 1 (Adversarial Review)        │       │  Expert 2 (Cross-Checks Exp 1 & Pk)   │
│  - Counterexamples & invariants       │ ─────►│  - Validates Exp 1 objections         │
│  - Emits structured verdict           │       │  - Emits structured verdict           │
└───────────────────────────────────────┘       └───────────────────┬───────────────────┘
                                                                    │
                                                                    ▼
                                                ┌───────────────────────────────────────┐
                                                │  Moderator Reconciliation             │
                                                │  - Evaluates counterexamples          │
                                                │  - Updates statuses (CONFIRMED/REVISED)
                                                └───────────────────┬───────────────────┘
                                                                    │
                                            (Loop up to 3 rounds until consensus)
                                                                    │
                                                                    ▼
                                                [ Final Synthesis & Audit Trail ]
```

#### Key Architectural Principles
1. **Named Points ($P_1, P_2, \dots$) State Machine:**
   The deliberation decomposes the problem into atomic, verifiable assertions ($P_1, P_2, \dots$). Each point transitions through explicit states:
   * `PROPOSED`: Initial assertion or architectural proposition.
   * `CONFIRMED`: Verified with an explicit invariant proof or edge-case verification rationale.
   * `REVISED`: A concrete counterexample was demonstrated, and the proposition was amended.
   * `CONTESTED`: An active failure scenario or objection was raised and is under review.
   * `SPLIT`: If irreducible disagreement persists after the maximum rounds (default: 3), the Moderator documents the competing trade-offs (e.g. throughput vs memory) rather than forcing an artificial consensus.
2. **Sequential Turns:**
   Deliberation proceeds sequentially within each round. Expert 2 sees Expert 1's stated objections and counterexamples, and Expert 3 cross-checks all prior critiques, enabling progressive refinement.
3. **Popperian Anti-Sycophancy:**
   Models are instructed that empty praise or generic agreement is discarded. Approving a point requires providing a `verification_rationale`. If any model demonstrates a reproducible counterexample, it strictly outweighs generic confirmations.
4. **Private Scratchpad, Public Utterance:**
   Internal thinking tokens (`<think>` or `reasoning_content`) from reasoning models are streamed live to the user in Rich terminal panels, but stripped from prompts sent to peer models. This prevents cognitive contagion and eliminates token bloat.
5. **Read-Only Verification Tools:**
   Experts have access to inspection tools (`read_file`, `search_grep`, `find_symbol`, `search_web`, etc.) capped at 2 loops per turn, allowing them to verify real code or documentation before making claims.
6. **Audit Trail Persistence:**
   The full transcript—including round-by-round critiques, reasoning scratchpads, and point status tables—is automatically saved to `.chatty/roundtable_last.md` and can be inspected anytime via the `/roundtable_log` slash command.

---

## Sandboxed File System Tools

The chatbot uses function-calling to interface with the sandbox workspace. Directly invoking command-line file manipulation programs (e.g. `cat`, `grep`, `find`) in `run_command` is blocked by safety filters in [validate_command_safety](file:///tmp/chatty/src/chatty/safety.py#L168). The agent is required to use the appropriate structured tools:

### File Manipulation Tools
- **`list_dir`**: Explores directories inside the sandbox. Truncates output above `--max-dir-items` to prevent token flooding.
- **`read_file`**: Reads text files. Accepts optional `start_line` and `end_line` parameters (1-indexed), supports displaying line numbers, and honors `--max-read-chars`.
- **`write_file`**: Writes full text contents to a file.
- **`patch_file`**: Replaces one or more unique blocks of code inside a file using Aider-style SEARCH/REPLACE blocks (or direct `search`/`replace` parameters). Highly robust to whitespace and indentation differences (automatically adjusts output indentation to match the file). Supports unique sub-line (intra-line) replacements, chaining multiple blocks sequentially in one patch parameter, detailed mismatch diagnostics, a `dry_run` simulation mode, and returns applied unified diffs.
- **`format_file`**: Styles source files using appropriate project formatters (`black`/`ruff`/`yapf` for Python, `clang-format` for C/C++, `prettier` for web). Automatically detects repo configuration files (`.style.yapf`, `.clang-format`, `pyproject.toml`, `.prettierrc`) and discovered installed system formatters, or accepts custom formatter rules. Displays diff results.
- **`move_file`**: Renames or moves files and directories safely inside the sandbox boundaries.
- **`copy_file`**: Recursively copies file system structures.
- **`delete_file`**: Permanently removes a file. Fails on directories.
- **`delete_directory`**: Permanently removes a directory (optionally recursively).
- **`make_directory`**: Recursively builds directory trees.
- **`get_file_info`**: Retrieves file system metadata (modification dates, sizes, type, and line counts for text documents).
- **`hex_dump`**: Performs a hex dump or parses slices of binary files into integers of various widths (8/16/32/64-bit), endianness, and signedness.
- **`list_file_backups`**: Lists all available timestamped backups for a file path.
- **`read_file_backup`**: Reads the contents of a specific timestamped file backup (with optional range read and line numbering).

### Interactive Diff Review & File Approval (`auto_approve`)

Chatty provides human-in-the-loop review before files are modified on disk (`write_file` and `patch_file`):
- **Visual Color-Coded Diffs**: Before applying changes, Chatty renders a syntax-highlighted unified diff showing exactly what will be added, modified, or removed.
- **Interactive Decision Prompt**:
  - `[y]es` (or Enter): Approve and write the changes to disk.
  - `[n]o`: Reject the changes. Chatty returns a rejection status to the AI without modifying the file or creating a backup.
  - `[c]omment`: Provide direct textual feedback or instructions to the AI (e.g. `"Please retain existing comments and docstrings"`). The AI receives your guidance in the tool execution result and adapts immediately in the next loop.
  - `[a]uto-approve`: Approve this change and automatically approve all subsequent file changes for the remainder of the session.
- **In-Session Toggles**:
  - `/auto_approve [on|off]`: Toggle or explicitly set auto-approval on the fly without restarting Chatty.
  - `/config auto_approve=true|false`: Dynamically view or update the configuration via `/config`.
- **Command-Line & Headless Options**:
  - `--auto-approve`: Start Chatty with auto-approval enabled from the command line.
  - In `--headless` mode, auto-approval is enabled by default to allow unattended execution.

### Model Context Protocol (MCP) Integration

Chatty natively supports the **Model Context Protocol (MCP)** standard over `stdio`, allowing you to connect external tool servers (databases, web scrapers, APIs, custom scripts) directly to Chatty:

#### 1. Configuration & Server Setup
Chatty automatically detects MCP server definitions from any of the following standard locations:
- `.chatty/mcp.json` (workspace or current working directory)
- `mcp.json` or `.mcp.json`
- `~/.config/chatty/mcp.json`
- Or explicitly via `--mcp-config <path>`

The configuration syntax follows the standard `mcpServers` format:

```json
{
  "mcpServers": {
    "github": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": {
        "GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_..."
      }
    },
    "postgres": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-postgres", "postgresql://localhost/mydb"]
    }
  }
}
```

#### 2. Automatic Tool Discovery & Execution
- **Dynamic Tool Schema**: On session startup, Chatty initializes each server, retrieves its exposed tools, and registers them directly into the LLM's function schema with a server identifier tag (`[MCP: server_name]`).
- **Conflict-Free Namespacing**: If tool names are unique across servers, the LLM can call them directly by name (e.g. `get_issue`). If multiple servers provide a tool with the same name, Chatty provides namespaced routing (`mcp__<server>__<tool>`).
- **Seamless Execution**: When the LLM decides to call an MCP tool, Chatty dispatches the JSON-RPC request to the server process over `stdio`, collects the resulting text or image content, and feeds it back to the conversation.

#### 3. In-Session Inspection (`/mcp`)
- `/mcp` or `/mcp list`: Displays a formatted status table of all connected MCP servers, commands, connection health, and registered tools.
- `/mcp reload`: Hot-reloads configuration files and restarts MCP server subprocesses without restarting Chatty.
- `--no-mcp`: Disable MCP server discovery and execution for lightweight sessions.

### Scratchpad & Workspace Cleanliness (`.chatty/scratch/`)
Chatty instructs the agent to store all temporary test scripts, one-off execution snippets, scratchpad notes, and intermediate debug files inside `.chatty/scratch/` (relative to the sandbox root) to prevent workspace clutter and avoid polluting `git status`. When exiting Chatty, if any files exist in `.chatty/scratch/`, the CLI interactively prompts whether you want to clean them up or preserve them.

### Persistent Configuration & Task Model Selections (`.chatty/config.json`)
Chatty remembers your latest model selections for each task (`main`, `oracle`, `discovery`, `roundtable_models`, `roundtable_moderator`) and runtime configuration settings (`api_timeout`, `api_delay`, `auto_approve`, etc.) inside the project's `.chatty/config.json` file.
When launching Chatty in a project without specifying model or configuration options on the command line, Chatty automatically reuses the latest selections recorded in `.chatty/config.json` (and automatically migrates legacy `.chatty/models.json` if found):
```json
{
  "models": {
    "main": "qwen2.5-coder:7b",
    "oracle": "deepseek-coder",
    "discovery": "google/gemini-2.5-flash:free",
    "roundtable_models": [
      "ollama/qwen2.5-coder:7b",
      "ollama/llama3.2:3b",
      "openrouter/google/gemini-2.0-flash-lite:free"
    ],
    "roundtable_moderator": "ollama/qwen2.5-coder:7b"
  },
  "config": {
    "api_timeout": 120.0,
    "api_delay": 2.5
  }
}
```
Updating models via CLI arguments or interactive slash commands (`/model`, `/oracle`, `/discovery_model`, `/roundtable_models`, `/roundtable_moderator`) automatically persists the selection to `.chatty/config.json`. Similarly, updating runtime settings via `/config key=value` or dedicated toggles (like `/auto_approve`) automatically persists the configuration without requiring a session restart.


### Code Search & Diagnostics
- **`discover_context`**: Delegates codebase reconnaissance to a fast scout discovery agent. The discovery agent explores the workspace using read-only tools to compile a structured dossier of target files, line spans, key definitions, and architectural notes for a given task.
- **`search_grep`**: Performs recursive regular expression string matching on files. Can report line numbers (`line_numbers: true`) to aid editing.
- **`locate_files`**: Finds files recursively matching glob configurations (e.g., `**/*.py`).
- **`get_outline`**: Extracts symbols (classes, functions, methods) defined in a specific file.
- **`find_symbol`**: Searches symbol definitions across the entire workspace.
- **`run_tests`**: Runs test scripts (`pytest`, `npm test`, custom targets).

### Web & Information Retrieval
- **`web_research`**: Primary web tool for the LLM. Delegates technical documentation research, API exploration, and troubleshooting to the autonomous web scout agent. The scout issues iterative queries, fetches and parses web pages, and synthesizes a concise technical briefing with verbatim code snippets and citations without cluttering the main conversation history.
- **`fetch_url`**: Directly fetches the text content of an explicit public URL. Automatically parses both HTML (converting it to clean plain text) and PDF documents. For scanned PDFs (which lack a text layer), it features an optional zero-overhead OCR fallback utilizing `pytesseract` and `pdf2image` dynamically if available on the host system.
- **`search_web`**: Search backend used by the web research scout (supporting multiple providers via environment variables in priority order):
  - **Tavily**: Set `TAVILY_API_KEY` (highly recommended for clean, parsed AI search results).
  - **Brave Search**: Set `BRAVE_API_KEY` (independent, privacy-focused search).
  - **Google Custom Search**: Set `GOOGLE_API_KEY` and `GOOGLE_CSE_ID` (legacy Google search engine).
  - **Serper**: Set `SERPER_API_KEY` (Google search proxy).
  - **SerpApi**: Set `SERPAPI_API_KEY` (Google search proxy).
  - **Bright Data**: Set `BRIGHTDATA_API_KEY` (or `BRIGHT_DATA_API_KEY`) and optionally `BRIGHTDATA_ZONE` (defaults to `serp`).
  - **Yahoo Scraper**: Default fallback if no keys are provided (unreliable for heavy use).

### Command & Background Execution
- **`run_command`**: Runs shell commands from the sandbox directory.
  - *Safety Restrictions*: Monitored by safety checks to block commands that attempt directory escapes, or attempt to circumvent tool guidelines by calling commands like `cat`, `grep`, `find`, `sed`, `awk`, `less`, `more`, `wc`, `kill`, `pkill`, `killall`, `cp`, `mv`, `rm`, `rmdir`, `mkdir`, `ls`, `dir`.
  - *Output Controls*: Supports `output_filter` (regex matching), `head_lines`, and `tail_lines` parameters to prevent token overflow.
  - *Asynchronous Process Execution*: Commands that block or run indefinitely are automatically backgrounded by the session, returning a `Task ID` (e.g., `task_1`).
- **`check_background_command`**: Inspects status, reads output, and checks exit status code of background processes using their `task_id` (supports wait timeouts up to 60s).
- **`peek_task_output`**: Peeks at the currently accumulated output of a background task without blocking or changing its running status.
- **`kill_process`**: Kills a running background subprocess.
- **Background Task Management (`/task` / `/tasks`)**: Interactively list running tasks (`/task` or `/task list`), inspect their live output (`/task show <task_id> [N]` or `/task <task_id>`), or terminate them (`/task kill <task_id>`).
- **`sleep`**: Pauses execution for a specified number of seconds.
- **`ask_question`**: Prompts the user with a question or selectable options to confirm decisions or resolve ambiguity.
- **`ask_oracle`**: Consults a more advanced oracle model for advice or suggestions when stuck on a difficult reasoning step, logic problem, or complex code generation.
- **`ask_roundtable`**: Consults a panel of expert models to deliberate on a complex architectural decision, bug diagnosis, or algorithm design through structured point-by-point consensus.

---

## Sandboxing & Execution Architecture

Chatty implements a layered security approach to execute commands safely, isolate file operations, and protect the host system.

### 1. User-Space Safety Filtering
Every command sent to `run_command` is statically parsed and verified by [validate_command_safety](file:///tmp/chatty/src/chatty/safety.py#L168). It blocks common shell commands (such as `cat`, `grep`, `find`, `cp`, `mv`, `rm`, `ls`, etc.) to force the LLM to use structured sandbox API tools rather than arbitrary shell execution.

Additionally, Python script executions (either run inline with `python -c` or loaded from `.py` files) are parsed into an Abstract Syntax Tree (AST) to extract their structural signature. If direct filesystem operations (like `open`, `write`, `os.remove`, etc.) are detected, the execution is blocked, and the chatbot prompts the user interactively to allow or deny the script, or whitelist its signature.

### 2. Pluggable Execution Backends (`--backend`)
Chatty supports multiple execution backends to run commands generated by the LLM:
* **`docker`**: Spawns and manages a companion Docker container for hermetic isolation.
* **`bwrap`**: Uses Linux Bubblewrap unprivileged namespaces (`user`, `pid`, `ipc`, `uts`, `cgroup`) and read-only filesystem mounts.
* **`landlock`**: Uses the Linux Landlock LSM to restrict filesystem access at the kernel level.
* **`none`**: Direct user-space execution on the host without sandboxing.
* **`auto`** *(Default)*: Automatically selects the most secure available backend using the following resolution hierarchy:
  1. **Docker companion container**: Selected if Docker tools are installed and the daemon is reachable.
  2. **Bubblewrap (`bwrap`)**: Selected if Bubblewrap is installed and capable of unsharing namespaces.
  3. **Linux Landlock**: Selected if Docker/Bubblewrap are unavailable, the host is Linux (kernel 5.13+), and Landlock binary compiles.
  4. **Strict Sandboxing Check**: If neither Docker, Bubblewrap, nor Landlock is available and a `--sandbox` directory was explicitly specified, Chatty immediately aborts with an error to prevent accidental un-sandboxed execution. To run commands directly on the host, explicitly pass `--backend none`.

### 3. Companion Docker Container Backend
When the Docker backend is active, Chatty manages the entire lifecycle of an isolated companion container:
* **Hermetic Environment**: Isolates network, process, and PID namespaces while preventing host filesystem pollution.
* **Persistent Workspace Containers**: Companion containers are named deterministically per workspace (`chatty-<folder>-<hash>`). Any packages installed by the agent or user (`sudo apt install`, `pip install`, tools, compilers) persist across chat sessions and survive host reboots.
* **Resource Management**: When exiting Chatty, the container is cleanly stopped (`docker stop`) to release host CPU and RAM without deleting its filesystem layers. On the next session, Chatty restarts it in ~0.2s.
* **Volume Mount**: Mounts the host sandbox directory directly into `/workspace` inside the container (`-v <host_sandbox>:/workspace:rw`).
* **User & Environment Matching**:
  - Runs commands using the host user's UID and GID, ensuring all files created inside the container are owned by your host user.
  - Sudo is pre-configured with `NOPASSWD` inside the container so the LLM or user can install system dependencies.
  - User binaries (`~/.local/bin`) and project virtual environments (`/workspace/.venv/bin`) are prioritized on `PATH`.
* **Interactive Container Command (`/docker`)**:
  - Run arbitrary shell commands directly inside the companion container: `/docker <command>` (or `/container <command>`).
  - Example: `/docker pytest`, `/docker sudo apt update`, `/docker python3 -m pip install ...`.
  - Reset container to a pristine state: `/docker reset`.
* **Resetting & Ephemeral Containers**:
  - `--docker-reset`: Recreate the container from the base image on startup.
  - `--docker-ephemeral`: Run as a throwaway container that is deleted immediately upon session exit.
* **Process Lifetime & Background Tasks**: Commands taking longer than 10 seconds automatically transition to background tasks. Chatty tracks process IDs inside the container (`/tmp/<task_id>.pid`) to guarantee that terminating a background task cleanly terminates the remote process tree without leaving orphaned processes.
* **Automatic Image Management**:
  - Built-in user-specific image tag (`chatty-sandbox:<user>`) built from Chatty's default Dockerfile template (Debian Stable with Python, pip, modern pytest, C/C++ compilers, and development tools).
  - Custom Base Image: Configure the base image used during build via `--docker-base-image <image>` (defaults to `debian:stable-slim`).
  - Custom Dockerfile: Point to a custom Dockerfile via `--dockerfile <path>`.
  - Rebuilding: Force a rebuild using `--docker-build` (automatically recreates the container to use the new image).
  - Custom Image: Use an existing image tag via `--docker-image <tag>`.
* **Custom Docker Host**: Specify a custom Docker endpoint (e.g. TCP forwarder, rootless Docker, Colima, OrbStack, or Podman socket) via `--docker-host <endpoint>`:
  ```bash
  chatty --docker-host tcp://127.0.0.1:2375
  chatty --docker-host unix:///run/user/1000/docker.sock
  ```
  > **Tip (Bridging into unprivileged containers or sandboxes with `socat`)**:
  > If Chatty is running inside an isolated sandbox or container that shares the host network but does not have `/var/run/docker.sock` mounted (such as a Bubblewrap sandbox), you can forward the Docker socket to localhost on the host machine:
  > ```bash
  > # Run on host:
  > socat TCP-LISTEN:2375,bind=127.0.0.1,reuseaddr,fork UNIX-CLIENT:/var/run/docker.sock &
  > ```
  > Then connect Chatty from inside the sandbox using:
  > ```bash
  > chatty --docker-host tcp://127.0.0.1:2375
  > ```
* **Custom Docker Network**: Specify a custom Docker network for the companion container via `--docker-network <network>` (useful for enabling IPv6 or sharing the host network):
  - **IPv6-enabled bridge network (recommended for IPv6 hosts without editing `/etc/docker/daemon.json`)**: On Docker 27+, create a persistent IPv6 bridge network once (survives reboots; no `root` needed beyond Docker access):
    ```bash
    docker network create --ipv6 --subnet fd00:dead:beef::/64 chatty-ipv6
    ```
    Then start Chatty with:
    ```bash
    chatty --docker-network chatty-ipv6
    ```
    Existing persistent workspace containers are automatically attached to the specified network on startup without losing container state.
  - **Host networking** (shares the host network namespace directly, trading network isolation for zero-setup host IPv4/IPv6):
    ```bash
    chatty --docker-network host
    ```
* **Host Path Translation (`HOST_PATH_MAP`)**: When Chatty runs inside an outer container or sandbox namespace (such as Bubblewrap) and connects to a Docker daemon running on the host, volume mount sources must be specified using the host's physical paths rather than sandbox-internal paths. Set the `HOST_PATH_MAP` (or `CHATTY_HOST_PATH_MAP`) environment variable to translate prefixes:
  ```bash
  export HOST_PATH_MAP="/sandbox/path=/host/path:/other/sandbox=/other/host"
  ```
  Multiple mappings can be delimited by colons (`:`), semicolons (`;`), or commas (`,`). Longer and more specific prefixes automatically take precedence over parent paths.
* **Container Lifecycle & Pruning**: Ephemeral containers are tagged with `chatty.ephemeral=true` and pruned automatically on startup, while persistent workspace containers are retained until explicitly reset.
* **Safe Secret Injection (Credential Egress Proxy)**:
  - Sandboxed containers grant passwordless `sudo` rights so agents can install system tools. Exposing secrets directly as container environment variables or files would allow an LLM to read or exfiltrate them.
  - Chatty runs a zero-trust, host-side credential proxy bound to an ephemeral port on `0.0.0.0` (accessible only from loopback and private Docker bridge networks).
  - Outbound calls originating inside the container are routed through the proxy using standard SDK endpoint environment variables, injecting credentials on the host without the container ever knowing the secret strings:
    - **Hugging Face (`HF_TOKEN`, `HUGGING_FACE_HUB_TOKEN`)**: Injects `Authorization: Bearer <TOKEN>` into `https://huggingface.co` via `HF_ENDPOINT`.
    - **Cloudflare R2 (`CLOUDFLARE_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`)**: Routes requests to `https://<account_id>.r2.cloudflarestorage.com` via `AWS_ENDPOINT_URL_S3` and signs requests dynamically on the host using AWS SigV4.
    - **AWS S3 (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`)**: Routes to `https://s3.amazonaws.com` via `AWS_ENDPOINT_URL` and signs with AWS SigV4.
    - **Google Cloud Storage (GCS)**: Leverages `STORAGE_EMULATOR_HOST` to switch the `google-cloud-storage` SDK to anonymous credentials inside Docker, while the host proxy refreshes and injects Google OAuth2 bearer tokens.
    - **OpenAI / Anthropic / GitHub / W&B**: Injects respective API keys via `OPENAI_BASE_URL`, `ANTHROPIC_BASE_URL`, `GITHUB_API_URL`, and `WANDB_BASE_URL`.
  - **Granular Storage Read/Write Whitelist**: Cloud storage routes (R2, S3, GCS) are read-only (`GET`/`HEAD`) by default for security. Write, upload, and delete operations (`PUT`/`POST`/`DELETE`) can be selectively enabled for specific buckets or URL patterns via `CHATTY_RW_URLS` or `--rw-urls` (e.g. `'s3://scratch;r2://artifacts/*;gs://staging'`). Upstream body streaming uses `UNSIGNED-PAYLOAD` and memory-bounded socket streams without loading file payloads into RAM.
  - **Output Scrubbing**: As defense-in-depth, all command outputs (`stdout` and `stderr` in foreground commands, background checks, and output peeks) automatically scrub configured secrets with `[REDACTED_SECRET]`.
  - Can be toggled with `--docker-auth-proxy` or `--no-docker-auth-proxy` (enabled by default).

### 4. Bubblewrap (bwrap) Process & Namespace Sandboxing
When Bubblewrap (`bwrap`) is available on Linux, Chatty provides instant, zero-daemon process and filesystem isolation using unprivileged Linux namespaces (`user`, `mount`, `pid`, `ipc`, `uts`, `cgroup`).

#### Containment Architecture (`.chatty/sbox/`)
All writable mounts created for the sandbox are strictly confined within a single host directory under `<sandbox>/.chatty/sbox/`:
```
<sandbox>/.chatty/sbox/
├── home/       # Mapped as /home/<user> (~/.local, ~/.cache, ~/.cargo, ~/.npm, ~/.micromamba)
├── upper/      # OverlayFS upper directory (receives CoW writes to /usr)
└── work/       # OverlayFS kernel scratchpad directory
```

* **Zero Host Contamination**: System directories (`/bin`, `/lib`, `/etc`, etc.) are mounted read-only (`--ro-bind / /`).
* **OverlayFS on `/usr`**: Reads hit the host's compilers, Python runtime, and libraries. Writes land cleanly in `<sandbox>/.chatty/sbox/upper/`. If the host filesystem does not support unprivileged OverlayFS, Chatty automatically detects this at startup and falls back to read-only `/usr`.
* **Isolated Synthetic `$HOME` (Privacy & Leak Prevention)**:
  The user's real host `$HOME` (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.bash_history`, personal files) is **completely hidden** from the sandbox. Bubblewrap bind-mounts `<sandbox>/.chatty/sbox/home/` over `$HOME`.
* **Single Nuke / Reset (`/bwrap reset`)**:
  Deleting `<sandbox>/.chatty/sbox/` instantly restores the environment to a pristine state. You can run `/bwrap reset` mid-session or start with `--bwrap-reset`. Run `/bwrap status` to view persistent disk usage.
* **Pre-Configured Toolchain Environment & Auto-Provisioning**:
  - `MAMBA_ROOT_PREFIX=$HOME/.micromamba`
  - `PATH=$HOME/.micromamba/bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin`
  - If `micromamba` is not installed on the host, Chatty automatically bootstraps the standalone static binary into `~/.cache/chatty/bin/` and copies it into `<sandbox>/.chatty/sbox/home/.local/bin/micromamba` so package management works out of the box with zero host installation required.
* **Host Companion Daemon (`bwrap_companion.py`)**:
  When Chatty itself runs inside a locked-down container or outer sandbox where nested user namespaces (`CLONE_NEWUSER`) are blocked by outer security profiles, Chatty provides a host companion daemon:
  ```bash
  # Run on host:
  python3 -m chatty.bwrap_companion --socket-path /tmp/chatty_bwrap.sock
  ```
  The companion daemon listens on a UNIX domain socket, supports 4-byte length-prefixed framing (handling arbitrary payload and command sizes > 64KB), and runs Bubblewrap sandboxes natively on the host on behalf of the containerized session.

#### Bubblewrap Sandbox Quirks & Limitations

> [!NOTE]
> Bubblewrap runs entirely as an **unprivileged regular user**. Understanding the following quirks will help you configure packages and workflows effectively:

1. **Why `sudo apt-get` fails inside Bubblewrap**:
   - **Host Root DAC Check**: The host's `/usr/bin`, `/usr/lib`, and `/usr/include` directories are owned by the real host root (`UID 0`). Because an unprivileged user namespace cannot map the real host root, existing directories appear inside the sandbox as owned by `nobody` (`UID 65534`) with permissions `755` (`drwxr-xr-x`). The container's `UID 0` (your user outside) is treated as "other", and the Linux kernel's OverlayFS driver blocks writing new files directly into lower directories with `Permission denied`.
   - **Single-UID Mapping**: Without system-wide `/etc/subuid` setup, only a single UID is mapped inside the user namespace. Debian packages contain files owned by system accounts (e.g. `man:root` [UID 6] or `_apt` [UID 105]). When `dpkg` calls `fchownat()`, the kernel returns `EINVAL` (Invalid argument), which aborts installation.
   - **Post-Install & Service Scripts**: Debian packages invoke `update-alternatives` and system service scripts that expect full system administrative state.

2. **How to install packages inside Bubblewrap**:
   - **Language Package Managers**: `pip` (or `pip install --user`), `npm`, `cargo`, and `go` install directly into the isolated `$HOME` (`~/.local`, `~/.npm`, `~/.cargo`) or project workspace. They work out of the box with zero errors.
   - **Native Compilers, Toolchains & System Libraries**: Use **`micromamba`** (or `conda`):
     ```bash
     micromamba install -y -c conda-forge clang cmake ninja
     ```
     Micromamba packages are pre-compiled, fully relocatable, and install directly into `$HOME/.micromamba/` without requiring `root` or `apt-get`. Chatty's system prompt automatically instructs the LLM to use `micromamba` when running under Bubblewrap.
   - **When to use Docker instead**: If your workflow requires `apt-get install`, building kernel modules, or running `systemd` / daemon services, use `--backend docker`. In Docker, the container has full root privileges and a native Debian package database.

### 5. Kernel-Level Linux Landlock Sandboxing
On Linux (kernel version 5.13+), Chatty provides transparent, compile-on-demand process isolation using the Linux **Landlock LSM (Linux Security Module)**. 

#### Compilation Flow
When a chatbot session is initialized (see [ChatbotSession](file:///tmp/chatty/src/chatty/session.py#L216)), Chatty checks if:
1. The operating system is Linux.
2. GCC or Clang is installed.

If these conditions are met, [compile_landlock_binary](file:///tmp/chatty/src/chatty/landlock.py#L13) builds the C-based wrapper helper [landlock_exec.c](file:///tmp/chatty/src/chatty/landlock_exec.c) into an executable binary `landlock_exec`. The binary is cached in the package directory or under the user's cache folder (`~/.cache/chatty/`) to avoid compilation overhead on subsequent startup.

#### Restrictive Access Rules
When executing a shell command via `run_command`, the execution argument is wrapped using [wrap_command_with_landlock](file:///tmp/chatty/src/chatty/landlock.py#L71), transforming it into:
```bash
landlock_exec --ro / --rw <sandbox_dir> --rw <temp_dir> -- /bin/sh -c "<command>"
```
The [landlock_exec](file:///tmp/chatty/src/chatty/landlock_exec.c) binary interacts with the Linux kernel to apply rules before spawning the target process:
* **Read-Only Paths (`--ro`)**: Allows reading from `/` (the root filesystem). This enables reading standard system executables, Python runtimes, shared libraries (`/lib`, `/usr/lib`), and general command dependencies.
* **Read-Write Paths (`--rw`)**: Specifically permits file writes, directory creation, and removals only inside the target `<sandbox_dir>` and the system's temporary directory. Any attempts to write elsewhere on the filesystem will fail with a `Permission denied` error.
* **No New Privileges**: Configures `prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)` so that processes cannot escalate privileges.
* **Kernel Enforcement**: Enforces the ruleset using the `landlock_restrict_self` system call, sealing the sandbox rules for the current process and all future sub-processes.

### 6. Out-of-Sandbox Path Whitelisting
To allow the chatbot to access files or directories outside the sandboxed folder:
* **Default Permissions**: By default, the system temporary directory (`/tmp` / `tempfile.gettempdir()`) is included in the Read-Write whitelist to allow temporary file operations matching the sandbox environment.
* **CLI Startup Whitelist**: Use the `--whitelist` (or `-w`) option to whitelist paths at startup.
  ```bash
  chatty -w /usr/include:ro -w /home/user/project
  ```
  Paths default to Read-Only (`ro`) unless suffixed with `:rw` (Read-Write). Whitelisted paths are mounted into Docker companion containers, passed to Bubblewrap bind mounts, or passed to Landlock accordingly.
* **Interactive Whitelisting**: If the agent attempts to read or write a file outside the sandbox that is not whitelisted, Chatty will prompt you interactively:
  * `[y]es`: Allow access for this operation once.
  * `[n]o`: Deny access.
  * `[a]lways`: Whitelist the specific file for the rest of the session.
  * `[p]arents`: Show a menu to select and recursively whitelist a parent directory.
* **Session Management**: Use the `/whitelist` (or `/permissions`) slash command to inspect or manage whitelisted paths on the fly.

---

## Extending Chatty with Skills

**Skills** are modular system prompt extensions and runbooks that give the LLM custom domain knowledge. Under the standard, a skill is structured as a directory containing a required `SKILL.md` file (for example, see [skills/greetings/SKILL.md](file:///tmp/chatty/src/chatty/skills/greetings/SKILL.md)) and optional helper subfolders:

```text
skills/database_guidelines/
├── SKILL.md          # Required: Main instruction file with YAML frontmatter
├── scripts/          # Optional: Helper scripts and utilities
├── examples/         # Optional: Reference implementations
├── resources/        # Optional: Additional assets or templates
└── references/       # Optional: Detailed documentation or manuals
```

### SKILL.md Structure
The `SKILL.md` must start with YAML frontmatter containing the `name` and `description` fields:
```markdown
---
name: database-operations
description: Instructions for SQL query formatting and schemas.
---
Always format queries in uppercase... (Rest of system guidelines)
```

### Discovery Locations
Chatty automatically discovers skills and plugins by searching recursive and machine-local customization roots:
1. **Workspace Customizations**: Searches for folders named `.agents/`, `.agent/`, `_agents/`, `_agent/`, or `.chatty/` by walking up parent directories from the current working directory to the repository root.
2. **Global Customizations**: Loads customizations globally from `~/.chatty/config/`.
3. **Built-in Package Skills**: Automatically loads default skills packaged with Chatty.
4. **Configuration Manifests**: Explicitly registers additional paths using `skills.json` and `plugins.json` configs placed in customization roots.

### Progressive Disclosure
To conserve LLM context window size, Chatty uses progressive disclosure:
- By default, only the **names** and **descriptions** of all discovered skills are injected into the system instructions.
- The full content of a skill is loaded into context **only** when explicitly activated.
- If a skill is running in static mode (or configured to load permanently), all skills can be loaded statically on initialization.

### The `/skill` command
* `/skill`: Lists all available skills and those currently explicitly loaded.
* `/skill name1 name2`: Explicitly activates one or more skills.
* `/skill clear`: Clears all explicitly loaded skills. Loaded skills persist through session clears (via `/clear`).

---

## Context Optimization

To operate efficiently over long conversations, Chatty implements two main context optimization mechanisms:

### 1. Smart History Pruning
Before sending messages to the LLM, the [prune_history](file:///tmp/chatty/src/chatty/session.py#L1161) method limits the total context:
- Old tool outputs exceeding `--max-history-tool-chars` characters are truncated in memory and annotated with a `[TRUNCATED]` note.
- The latest messages (configured via `--history-keep-messages`) are kept fully raw to ensure the model retains precise local context.

### 2. Prompt Caching
When `--prompt-caching` is explicitly enabled or when using static skills with OpenRouter, Chatty injects `cache_control: {"type": "ephemeral"}` metadata parameters:
- Applied to the system prompt message.
- Applied to the tools schema structure.
- Applied to the last two messages in the conversation queue.
This helps minimize token costs and reduces API response latencies for compatible model endpoints.

---

## Logging & Diagnostics

Chatty records session activity in a log file (default: `chatty.log`). The logging mechanism (configured in [setup_logging](file:///tmp/chatty/src/chatty/logging_setup.py#L42)) uses the [GlogFormatter](file:///tmp/chatty/src/chatty/logging_setup.py#L5) to output in standard Google logging syntax:

`Lyyyymmdd hh:mm:ss.uuuuuu process file:line] message`

- **`L`**: Level identifier letter (`D` for Debug, `I` for Info, `W` for Warning, `E` for Error, `F` for Critical/Fatal).
- **`yyyyymmdd hh:mm:ss.uuuuuu`**: Precise timestamps.
- **`process`**: OS Process ID.
- **`file:line`**: Source code location reporting the logging output.

*To disable file logging, run with `--log-file ""`.*

---

## Testing

Chatty comes with a comprehensive unittest suite located in `tests/`. You can execute tests from the project root:

```bash
pytest
# OR
python3 -m unittest discover tests
```
