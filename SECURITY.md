# Security model

Use private vulnerability reporting on the repository when available. Otherwise contact a maintainer privately before disclosing details. Remove secrets, database excerpts, URLs and personal information from reports.

## Accounts and local data

The Google Colab CLI authenticates the current OS user or WSL user. Each person should use a separate profile. Never copy a signed-in CLI directory, the personal configuration or a chat database between users. The application checks the live session list before reusing a saved runtime and before sending model requests or running remote tools. Stop any running VMs before signing out. Sign out with `colab logout` in the same environment where you signed in.

`colab-agent init` generates a fresh, random tunnel key per configuration. Keep it private. Managed Ollama refuses to start with a missing or default key. Local Ollama, third-party endpoints and other profiles have different access controls. Selecting an Ollama Cloud model sends the context of your requests to Ollama.

## Trust boundaries

- Only launch in trusted directories. Review .colab-agent.toml first. It can change approval policy, select an executable, submit a remote script, redirect prompts or credentials and select storage paths. Configuration and VM setup occur before tool prompts.
- Ask automatically allows reads under the workspace. Review each diff and entire command. Allow once applies to one call and always applies to one tool until session switch, mode change or exit. Deny with feedback sends the explanation to the model.
- Auto-edits permits writes in the workspace. Outside writes display a warning and require confirmation even with session permission. Yolo allows all operations, including outside writes. The shell can access everything your account can access. Neither the workspace boundary nor .gitignore is a sandbox.
- Files, tool outputs and model responses may contain malicious instructions. Check paths, generated code and dependencies before execution. Remote commands run in the Colab kernel or its VM. Timeouts and Ctrl+C cannot guarantee cancellation of remote jobs.
- A [Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) exposes a public URL. Anyone with it may access an unauthenticated service. Native Ollama does not enforce bearer authentication. A non-default tunnel_key (or non-default api_key when tunnel_key is empty) enables a separate bearer gateway on managed Ollama VMs. It only permits model listing and chat completions. Never use the default colab-local value as a secret. The key is included in the VM bootstrap and may be saved by Colab CLI history. A non-default api_key is configured for llama.cpp and forwarded to custom servers, which must verify it themselves. Prefer a private authenticated endpoint. Protect URLs, CLI history and keys.
- Review upstream installers and downloads before use. The VM downloads server dependencies and cloudflared from upstream. Run only on permitted compute. Release VMs with the stop command.
- SQLite, exports and remote CLI history may contain unencrypted prompts, source code, arguments, URLs and outputs. Protect them with OS permissions and disk encryption. Do not commit credentials. Revoke exposed keys and terminate exposed VMs.
