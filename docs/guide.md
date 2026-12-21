# User guide

[Back to Colab Agent](../README.md)

## Architecture

```text
prompt_toolkit + Rich --> agent loop <--> SQLite (WAL, FTS5)
                               |
                     approval + tool registry
                      /                    \
          files + local shell      google-colab-cli --> VM kernel
                               |
                 httpx --> OpenAI-compatible API
                        (direct or Quick Tunnel)
```

- Stream Markdown, review unified diffs, edit multiple files and run commands.
- Resume per workspace, search raw history, export transcripts and compact context.
- Reuse a healthy VM, replace a stale one, or use your own HTTP endpoint.

## Terminal quickstart

Run in a trusted project. To use an already running local Ollama model or your own server, try

```sh
colab-agent --no-colab -p "List the top-level files"
colab-agent --endpoint http://127.0.0.1:8000/v1 --model my-model
```

To allocate a VM and install the model automatically, run `colab-agent`. Try `Explain @src/main.py`. Quote spaces as `@"my file.py"`. Use Alt+Enter or Ctrl+J for a new line, Enter to submit, Ctrl+C to cancel, Ctrl+D to exit. The VM stays allocated by default. Run `colab-agent stop` to release it.

```sh
colab-agent --gpu T4 start
colab-agent --gpu AUTO start
colab-agent gpus
colab-agent -c
colab-agent sessions
colab-agent --resume SESSION_ID
colab-agent search "migration"
colab-agent export SESSION_ID --format json --output transcript.json
colab-agent status
colab-agent restart
colab-agent stop
```

Global flags precede subcommands. Bare `--resume` opens the picker. `--continue` selects the latest conversation here. An explicit ID restores history in the current directory using current settings. The single-turn flag `-p` writes the final response to stdout and denies actions requiring a prompt.

## Configuration

See [config.example.toml](../config.example.toml). Precedence from highest to lowest is flags, environment, project `.colab-agent.toml`, global `~/.colab-agent/config.toml`, defaults. Use `COLAB_AGENT_SECTION_KEY`, e.g. `COLAB_AGENT_SERVER_API_KEY`, or short names like `COLAB_AGENT_MODEL`, `COLAB_AGENT_MODE` and `COLAB_AGENT_ENDPOINT`.

| Section | Settings and defaults |
|---|---|
| root | endpoint empty, no_colab false. External mode disables VM tools. |
| colab | adapter colab-cli, gpu T4 (or AUTO / L4 / A100 / H100 / G4 / CPU), fallback_gpus empty list, keep_alive_on_exit true, health_timeout_s 180, wsl_distro automatic, colab_cli_path colab |
| server | profile ollama, model qwen2.5-coder:7b, port 11434, context_window 32768, tunnel trycloudflare, api_key colab-local |
| server (custom) | custom_script local Python or Bash file takes precedence over custom_command, custom_health_path /health. Start a foreground HTTP server using PORT, MODEL and API_KEY. |
| agent | approval_mode ask, max_steps 25, max_output_chars 16000, shell_timeout_s 60, colab_exec_timeout_s 180, temperature 0.2, compact_threshold 0.8 |
| storage | db_path ~/.colab-agent/state.db, export_dir ~/.colab-agent/exports |

The llamacpp profile expects an HTTPS GGUF download URL or an absolute path on the VM. Set both profile and model before launch. The initial download and native build can take several minutes. One managed runtime is tracked per database. Changing configuration may replace it and discard VM files. SQLite retains raw messages when compacting. The estimate uses reported usage when available and approximately four characters per token otherwise.

## Interactive commands

| Command | Action |
|---|---|
| /help, /clear, /exit | Help, clear scrollback view, quit |
| /sessions, /resume [id], /new | Browse, switch, start fresh |
| /search query, /export [md or json] [path] | Search all history or save this session |
| /status, /gpus, /restart, /stop | Inspect VM, GPU eligibility/sessions, or control the VM |
| /model name, /profile name, /gpu type | Change live settings (`AUTO` tries eligible GPUs in order), potentially replacing the VM |
| /compact, /mode name | Summarize history or change approval mode |

## Safety and troubleshooting

Read [SECURITY.md](../SECURITY.md). Review project configuration **before launching**. Read tools run automatically. The default ask mode requests approval for writes and commands. Auto-edits allows workspace edits. Yolo allows everything. Local shell access is unrestricted. A Quick Tunnel URL is public and default Ollama lacks authentication. Run `colab-agent init` once or set a random `server.tunnel_key` in your global config before starting a managed Ollama VM. This enables an authenticated gateway limited to model discovery and chat. External endpoints use `server.api_key` separately. Use an authenticated direct endpoint for sensitive work.

- [Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) do not support SSE. The client requests a complete JSON response there and streams SSE on direct endpoints. A tunnel outage triggers health checks and bounded retries.
- If doctor reports missing prerequisites, run `colab sessions` in the same environment as the CLI. Check `wsl -l -v` on Windows. Doctor exits successfully when optional services are absent.
- If allocation fails, check quota, try CPU or supply `--endpoint`. If a remote command times out, verify its state with Colab before retrying. Stopping the local CLI may leave remote work running.
- No FTS5 support? Literal substring search remains available. Use a UTF-8 terminal for best results.

[Contributing](../CONTRIBUTING.md) · [MIT license](../LICENSE)

## Desktop controls

Use Ctrl+K (Command+K on macOS) to focus chat search, or Ctrl+N (Command+N) to start a new chat. Escape closes Options or dismisses model setup when Back is available, returning focus to the control that opened it. Chat shortcuts are inactive in setup, while the app is busy, or while a confirmation dialog is open. Confirmation dialogs start on the cancel or decline action.

Press Enter to send and Shift+Enter to insert a newline. Click the model name to change compute, or the folder to switch projects. Session permissions reset when you change chats or models. Full access requires an explicit selection on startup. A moving progress bar means the server did not report a total.

Use the same Colab CLI profile for authentication and compute. Configure `colab_cli_path` and `wsl_distro` in your personal settings. The background balance check skips project overrides of these two settings. If the balance is unavailable, check `colab usage` from the intended profile and click the counter to refresh.

For HTTP 503 during allocation, verify that you have opened Colab with the same account, check active sessions and retry later or select a smaller GPU. A positive balance does not guarantee capacity. If a VM is missing from the current account, confirm the account in the CLI before reconnecting. Changing Google logins does not stop VMs belonging to the previous account.
