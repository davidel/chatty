from typing import List, Dict, Any


TOOLS_SCHEMA = [
  {
    "type": "function",
    "function": {
      "name": "move_file",
      "description": "Move or rename a file or directory inside the sandboxed file system.",
      "parameters": {
        "type": "object",
        "properties": {
          "src": {
            "type": "string",
            "description": "The source file or directory path relative to the sandbox root."
          },
          "dest": {
            "type": "string",
            "description": "The destination file or directory path relative to the sandbox root."
          }
        },
        "required": ["src", "dest"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "copy_file",
      "description": "Copy a file or directory inside the sandboxed file system.",
      "parameters": {
        "type": "object",
        "properties": {
          "src": {
            "type": "string",
            "description": "The source file or directory path relative to the sandbox root."
          },
          "dest": {
            "type": "string",
            "description": "The destination file or directory path relative to the sandbox root."
          }
        },
        "required": ["src", "dest"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "delete_file",
      "description": "Delete a file or multiple files inside the sandboxed file system. Fails if a path is a directory.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "anyOf": [
              {
                "type": "string",
                "description": "The path to the file to delete relative to the sandbox root."
              },
              {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "description": "A list of paths to files to delete relative to the sandbox root."
              }
            ],
            "description": "The path (string) or list of paths (array of strings) relative to the sandbox root."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "delete_directory",
      "description": "Delete a directory or multiple directories inside the sandboxed file system.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "anyOf": [
              {
                "type": "string",
                "description": "The path to the directory to delete relative to the sandbox root."
              },
              {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "description": "A list of paths to directories to delete relative to the sandbox root."
              }
            ],
            "description": "The path (string) or list of paths (array of strings) relative to the sandbox root."
          },
          "recursive": {
            "type": "boolean",
            "description": "If true, deletes the directory (or directories) and all of its contents recursively. If false, fails if any directory is not empty. Defaults to false."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "make_directory",
      "description": "Create a new directory or multiple directories (and any parent directories recursively) inside the sandboxed file system.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "anyOf": [
              {
                "type": "string",
                "description": "The directory path to create relative to the sandbox root."
              },
              {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "description": "A list of directory paths to create relative to the sandbox root."
              }
            ],
            "description": "The path (string) or list of paths (array of strings) relative to the sandbox root."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "format_file",
      "description": "Format source code files using the appropriate formatter (e.g. yapf/black/ruff for Python, clang-format for C/C++/SystemVerilog/Verilog, prettier for JS/TS/HTML/CSS/MD, or built-in json/yaml tools). Automatically detects repo configuration files (such as .style.yapf, .clang-format, pyproject.toml, .prettierrc) if not specified. Supports single files, directories (e.g. 'src/'), glob patterns (e.g. 'src/**/*.py'), or multiple paths. Shows a diff of changes.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The file path, directory path (e.g. 'src/'), or glob pattern (e.g. 'src/**/*.py', '*.json') relative to the sandbox root."
          },
          "paths": {
            "type": "array",
            "items": {
              "type": "string"
            },
            "description": "Optional list of file paths, directory paths, or glob patterns relative to the sandbox root to format in batch."
          },
          "formatter": {
            "type": "string",
            "description": "Optional name of the formatter tool to use (e.g. 'yapf', 'clang-format', 'black', 'ruff', 'prettier', etc.). If omitted, chatty will autodetect from repository configuration files or fall back to the best available tool based on file extension."
          },
          "config_path": {
            "type": "string",
            "description": "Optional path to the tool-specific configuration file relative to the sandbox root (e.g. '.style.yapf', '.clang-format', 'pyproject.toml', 'prettier.config.js', etc.). If omitted, chatty will automatically search for repository-level configuration files."
          }
        }
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "patch_file",
      "description": "Apply search-and-replace edits to a file. You can either use the single 'patch' parameter (for one or more Aider-style SEARCH/REPLACE blocks) or use the direct 'search' and 'replace' parameters for a single edit. Supports full-line edits as well as unique sub-line (intra-line) replacements, and returns the applied unified diff.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The file path relative to the sandbox root."
          },
          "patch": {
            "type": "string",
            "description": "One or more SEARCH/REPLACE blocks. Each block must use the exact format:\n<<<<<<< SEARCH\n[exact lines of code or unique substring to replace]\n=======\n[new code replacement]\n>>>>>>> REPLACE\n\nCRITICAL RULES:\n1. The SEARCH block must match a unique sequence of consecutive lines (or a unique intra-line substring) in the target file.\n2. The SEARCH block must contain enough context to uniquely identify the location. If not unique, the patch will fail.\n3. Do not include line numbers or file paths inside the block boundaries.\n4. Chaining multiple SEARCH/REPLACE blocks sequentially in this single parameter is supported for editing multiple locations in the file."
          },
          "search": {
            "type": "string",
            "description": "The exact sequence of consecutive lines (or unique intra-line substring) to search for. Use this along with 'replace' as an alternative to 'patch' for a single edit."
          },
          "replace": {
            "type": "string",
            "description": "The new code/text to replace the search block with. Use this along with 'search'."
          },
          "dry_run": {
            "type": "boolean",
            "description": "If true, simulates applying the patch and returns per-block status and diff without modifying the file or creating backups. Defaults to false."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "list_dir",
      "description": "List directory contents inside the sandboxed file system.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The directory path to list relative to the sandbox root. Defaults to '.' (root of sandbox)."
          }
        }
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "read_file",
      "description": "Read the text contents of a file inside the sandboxed file system, optionally restricted to a specific line range. Use this tool instead of shell commands like 'cat', 'head', 'tail', 'sed', 'awk', 'less', or 'more' via run_command.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The file path to read relative to the sandbox root."
          },
          "start_line": {
            "type": "integer",
            "description": "Optional starting line number to read (1-indexed, inclusive)."
          },
          "end_line": {
            "type": "integer",
            "description": "Optional ending line number to read (1-indexed, inclusive)."
          },
          "line_numbers": {
            "type": "boolean",
            "description": "Set to true to include 1-indexed line numbers at the beginning of each line (formatted as 'line_num: line_content'). Defaults to false."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "hex_dump",
      "description": "Inspect binary files by performing a hex dump or parsing slices of data into integers of various widths (8/16/32/64-bit), endianness, and signedness.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The file path relative to the sandbox root."
          },
          "start_offset": {
            "type": "integer",
            "description": "Optional starting byte offset (0-indexed). Defaults to 0."
          },
          "size": {
            "type": "integer",
            "description": "Optional number of bytes to read. Defaults to 256. Maximum is 16384."
          },
          "format": {
            "type": "string",
            "description": "Output representation. 'canonical' (hex + ASCII for 8-bit, or formatted address lines for larger widths), 'hex' (prefixed hex values e.g. 0x0f1a), 'dec' (decimal integers), 'raw' (raw continuous hex string, only valid for 8-bit). Defaults to 'canonical'."
          },
          "word_size": {
            "type": "integer",
            "description": "Group width in bits. Supported values: 8, 16, 32, 64. Defaults to 8."
          },
          "endian": {
            "type": "string",
            "description": "Byte order for multi-byte integers. Supported: 'little', 'big'. Defaults to 'little'."
          },
          "signed": {
            "type": "boolean",
            "description": "Whether to treat multi-byte integers as signed (true) or unsigned (false). Defaults to false."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "write_file",
      "description": "Write text content to a file inside the sandboxed file system. Restricts modifications to only inside the sandbox folder. WARNING: For editing existing files, you should use 'patch_file' instead of overwriting the entire file.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The target file path relative to the sandbox root."
          },
          "content": {
            "type": "string",
            "description": "The complete content to write into the file (or content to append if 'append' is true)."
          },
          "append": {
            "type": "boolean",
            "description": "Optional. If true, appends content to the end of the existing file instead of overwriting. Defaults to false."
          }
        },
        "required": ["path", "content"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "search_grep",
      "description": "Search for a regular expression pattern inside files in the sandbox directory (recursively) or inside a specific file. Binary files are automatically ignored.",
      "parameters": {
        "type": "object",
        "properties": {
          "pattern": {
            "type": "string",
            "description": "The python-compatible regular expression pattern to search for."
          },
          "path": {
            "type": "string",
            "description": "The relative directory or file path in the sandbox to start searching from. Defaults to '.'."
          },
          "line_numbers": {
            "type": "boolean",
            "description": "Set to true to include line numbers in the search results (formatted as 'file_path:line_number: content'). Set this to true if you plan to edit the matches later (e.g. using patch_file). Defaults to false."
          }
        },
        "required": ["pattern"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "run_command",
      "description": "Execute a shell command, returning its stdout, stderr, and exit status code. The command will run with its working directory (cwd) set to the sandbox folder. WARNING: You are strictly prohibited from using this tool to list directories (use list_dir), search files (use search_grep), find files (use locate_files), view/inspect files (use read_file/get_file_info), count lines/words (use get_file_info), or pause execution (use sleep). Using commands like 'ls', 'dir', 'grep', 'find', 'cat', 'head', 'tail', 'sed', 'awk', 'less', 'more', or 'sleep' directly will fail with an error. Always use get_file_info instead of 'wc -l' to count lines in files, and use the 'sleep' tool to pause execution.",
      "parameters": {
        "type": "object",
        "properties": {
          "command": {
            "type": "string",
            "description": "The exact shell command to execute. DO NOT append or pipe 'tail_lines=N', 'head_lines=N', or 'output_filter=regex' to the command string itself. Instead, pass those as separate JSON arguments to this tool call."
          },
          "output_filter": {
            "type": "string",
            "description": "Optional regular expression pattern. If specified, only lines from the output matching this pattern will be returned. Use this to filter large command outputs (e.g. to search for 'FAIL', 'Error', or specific test/log names) and prevent context window truncation. DO NOT pipe to grep or append '| output_filter=...' to the command parameter; pass it here as a separate argument."
          },
          "tail_lines": {
            "type": "integer",
            "description": "Optional. Only return the last N lines of the command output (similar to 'tail -n N'). Useful for viewing the end of long execution or build logs. DO NOT pipe to tail or append '| tail_lines=N' to the command parameter; pass it here as a separate argument."
          },
          "head_lines": {
            "type": "integer",
            "description": "Optional. Only return the first N lines of the command output (similar to 'head -n N'). Useful for viewing startup logs, headers, or initial error messages. DO NOT pipe to head or append '| head_lines=N' to the command parameter; pass it here as a separate argument."
          },
          "combine_stderr": {
            "type": "boolean",
            "description": "Optional. If true, standard error (stderr) is merged into standard output (stdout) and returned chronologically interleaved. Use this instead of appending '2>&1' to the command. Defaults to false."
          }
        },
        "required": ["command"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "check_background_command",
      "description": "Check the status, output, and exit status code of a command running in the background.",
      "parameters": {
        "type": "object",
        "properties": {
          "task_id": {
            "type": "string",
            "description": "The Task ID returned by run_command (e.g. 'task_1')."
          },
          "timeout": {
            "type": "number",
            "description": "Optional. The number of seconds to wait/block for the background task to complete (maximum 60 seconds; values above 60 are capped). If the task is still running after this timeout, the status will show that it is still running."
          },
          "output_filter": {
            "type": "string",
            "description": "Optional regular expression pattern to filter the output. If specified, only lines matching this pattern will be returned. Pass an empty string to clear any existing filter. Pass it here as a separate argument; do NOT append or pipe it to the command."
          },
          "tail_lines": {
            "type": "integer",
            "description": "Optional. Only return the last N lines of the command output. Pass -1 to clear any existing tail limit. Pass it here as a separate argument; do NOT append or pipe it to the command."
          },
          "head_lines": {
            "type": "integer",
            "description": "Optional. Only return the first N lines of the command output. Pass -1 to clear any existing head limit. Pass it here as a separate argument; do NOT append or pipe it to the command."
          }
        },
        "required": ["task_id"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "kill_process",
      "description": "Terminate a process running in the background using its Task ID.",
      "parameters": {
        "type": "object",
        "properties": {
          "task_id": {
            "type": "string",
            "description": "The Task ID of the background command to terminate (e.g. 'task_1')."
          }
        },
        "required": ["task_id"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "peek_task_output",
      "description": "Peek at the currently accumulated output of a background task or inspect the output of an exited command task without blocking or changing its running status.",
      "parameters": {
        "type": "object",
        "properties": {
          "task_id": {
            "type": "string",
            "description": "The Task ID of the command (e.g. 'task_1')."
          },
          "tail_lines": {
            "type": "integer",
            "description": "Optional. The number of recent lines of the output to peek (default: 20)."
          },
          "head_lines": {
            "type": "integer",
            "description": "Optional. The number of initial lines of the output to peek."
          },
          "output_filter": {
            "type": "string",
            "description": "Optional regular expression pattern. If specified, only lines matching this pattern will be returned."
          }
        },
        "required": ["task_id"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "locate_files",
      "description": "Locate files recursively inside the sandbox directory matching a glob pattern.",
      "parameters": {
        "type": "object",
        "properties": {
          "pattern": {
            "type": "string",
            "description": "The glob pattern to match (e.g., '*.py', '**/tests/*.json')."
          },
          "path": {
            "type": "string",
            "description": "The relative directory path to search from. Defaults to '.'."
          }
        },
        "required": ["pattern"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "get_file_info",
      "description": "Get metadata info (size, last modified, type, and line count for text files) about a path inside the sandbox. Use this tool instead of shell commands like 'wc' or 'wc -l' via run_command.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The target path relative to the sandbox root."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "fetch_url",
      "description": "Fetch the text content of a public URL and convert it to clean text (removes HTML tags/scripts/styles).",
      "parameters": {
        "type": "object",
        "properties": {
          "url": {
            "type": "string",
            "description": "The absolute HTTP/HTTPS URL to fetch."
          }
        },
        "required": ["url"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "run_tests",
      "description": "Run tests, linting, or verification suites for the project (e.g., pytest, verilator, iverilog, npm test, cargo test, go test, ctest, make test, meson test) or executes a custom test command.",
      "parameters": {
        "type": "object",
        "properties": {
          "command": {
            "type": "string",
            "description": "Optional custom command to run tests/linting (e.g., 'pytest tests/test_math.py', 'make test', or 'verilator --lint-only -y src -Isrc/include src/top.sv'). Specify any required include paths, library search paths, or source files directly in the command string."
          }
        }
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "sleep",
      "description": "Sleep for a specified number of seconds. Do NOT use this tool to wait for background commands/tasks to progress or finish; instead, use 'check_background_command' with the 'timeout' parameter.",
      "parameters": {
        "type": "object",
        "properties": {
          "seconds": {
            "type": "number",
            "description": "The number of seconds to sleep."
          }
        },
        "required": ["seconds"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "ask_question",
      "description": "Prompt the user with a free-form question or a list of options to select from in order to resolve ambiguity, confirm decisions, or clarify instructions.",
      "parameters": {
        "type": "object",
        "properties": {
          "question": {
            "type": "string",
            "description": "The question to present to the user."
          },
          "options": {
            "type": "array",
            "description": "List of selection choices for the user to pick from. REQUIRED whenever asking the user to choose among alternatives (do not omit or leave choices only in thinking/text, or none will be shown).",
            "items": {
              "type": "string"
            }
          },
          "multiple": {
            "type": "boolean",
            "description": "Optional. If true, the user can select multiple options (comma-separated). Only applicable if 'options' is provided. Defaults to false."
          }
        },
        "required": ["question"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "search_web",
      "description": "Search the web for a given query and return a list of matching results with titles, URLs, and text snippets.",
      "parameters": {
        "type": "object",
        "properties": {
          "query": {
            "type": "string",
            "description": "The search query to look up on the web."
          },
          "max_results": {
            "type": "integer",
            "description": "Optional. The maximum number of search results to return. Defaults to 10."
          }
        },
        "required": ["query"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "ask_oracle",
      "description": "Consult a more advanced oracle model for advice or suggestions when stuck on a difficult reasoning step, logic problem, or complex code generation.",
      "parameters": {
        "type": "object",
        "properties": {
          "query": {
            "type": "string",
            "description": "The specific question, prompt, or explanation of the stuck state to ask the oracle model. Include all necessary context. You can reference any local file using the '@PATH' syntax (e.g., '@src/main.py'), and its full contents will be automatically expanded and included in the query."
          }
        },
        "required": ["query"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "ask_roundtable",
      "description": "Consult a panel of expert models to deliberate on a complex architectural decision, bug diagnosis, or algorithm design through structured point-by-point consensus. Use this when facing difficult design trade-offs, concurrency issues, or uncertain implementation strategies.",
      "parameters": {
        "type": "object",
        "properties": {
          "query": {
            "type": "string",
            "description": "The specific question, architectural dilemma, or bug to deliberate. You can reference local files with '@PATH' (e.g., '@src/server.py') to expand their contents."
          },
          "max_rounds": {
            "type": "integer",
            "description": "Maximum deliberation rounds to run before concluding (default: 3)."
          },
          "relevant_files": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional list of local file paths providing direct context for the deliberation (e.g. ['src/server.py', 'src/auth.py']). Their contents will be automatically gathered and provided directly to all round-table models."
          },
          "context": {
            "type": "string",
            "description": "Optional background context, error trace, or architectural requirements to supply directly to the panel."
          }
        },
        "required": ["query"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "discover_context",
      "description": "Delegate codebase reconnaissance and context gathering to a fast scout discovery agent. The discovery agent explores the workspace using read-only search and outline tools to build a curated dossier of relevant files, exact line spans, key symbols, and architectural notes for a given task, without modifying any files.",
      "parameters": {
        "type": "object",
        "properties": {
          "task": {
            "type": "string",
            "description": "The specific feature, bug, topic, or implementation task for the discovery agent to investigate across the workspace."
          }
        },
        "required": ["task"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "web_research",
      "description": "Delegate external technical research and documentation investigation to an autonomous web scout agent. The agent executes web searches, reads documentation pages, and synthesizes a comprehensive briefing with verified verbatim code examples, API signatures, and citations without cluttering the main conversation history.",
      "parameters": {
        "type": "object",
        "properties": {
          "query": {
            "type": "string",
            "description": "The specific technical topic, library documentation, API usage, error message, or technology question to research online."
          }
        },
        "required": ["query"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "list_file_backups",
      "description": "List all available timestamped backups for a given file path. Backups are created automatically on every file write/patch/delete operation.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The file path relative to the sandbox root."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "read_file_backup",
      "description": "Read the contents of a specific timestamped file backup. This tool is read-only and does not modify any files.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The file path relative to the sandbox root."
          },
          "timestamp": {
            "type": "integer",
            "description": "The integer timestamp of the backup to read (retrieve this via list_file_backups)."
          },
          "start_line": {
            "type": "integer",
            "description": "Optional starting line number to read (1-indexed, inclusive)."
          },
          "end_line": {
            "type": "integer",
            "description": "Optional ending line number to read (1-indexed, inclusive)."
          },
          "line_numbers": {
            "type": "boolean",
            "description": "Set to true to include 1-indexed line numbers at the beginning of each line (formatted as 'line_num: line_content'). Defaults to false."
          }
        },
        "required": ["path", "timestamp"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "get_outline",
      "description": "Inspect the structural definition outline of a file inside the sandbox. Returns classes, functions, and methods with their line numbers. Uses the best available parser (LSP client -> Tree-Sitter -> AST -> Regex).",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string",
            "description": "The file path relative to the sandbox root."
          }
        },
        "required": ["path"]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "find_symbol",
      "description": "Search the global project-wide index for any symbol matching the given name (case-insensitive).",
      "parameters": {
        "type": "object",
        "properties": {
          "name": {
            "type": "string",
            "description": "The symbol name to search for."
          }
        },
        "required": ["name"]
      }
    }
  }
]

