<div align="center">

# Colab Agent

**Work on your local code with a model running on your computer or your own Google Colab runtime.**

[![CI](https://github.com/lioxiow/colab-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/lioxiow/colab-agent/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-0.1-9c88ed)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776ab)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-MIT-3a9279)](LICENSE)

[Download 0.1](https://github.com/lioxiow/colab-agent/releases/tag/v0.1) · [Get started](#get-started) · [Connect Colab](#connect-colab) · [User guide](docs/guide.md) · [Report a bug](https://github.com/lioxiow/colab-agent/issues/new/choose)

![Illustrated desktop preview showing a project, a proposed Python fix and Colab controls](docs/preview.svg)

</div>

Colab Agent is a desktop app and terminal assistant for coding with Ollama. Ask it to explain a file, review a proposed edit, then run a test. Your project stays on your computer. The selected model receives the prompts, file excerpts, history and tool output needed for the conversation.

**Version 0.1 is experimental and vibe-coded with OpenAI Codex.** Review generated changes and commands before approving them. This independent project is unaffiliated with Google, Ollama and OpenAI.

## Get started

### One-step all-in-one installer

The installer sets up `uv`, provisions Python 3.12 automatically, installs the desktop app and CLI, runs `colab-agent init` and `colab-agent doctor`, and creates a desktop shortcut.

- **Windows (PowerShell):**

  ```powershell
  irm https://raw.githubusercontent.com/lioxiow/colab-agent/main/install.ps1 | iex
  ```

  Or download and double-click `install.bat` from the repository root (pass `-WithColab` to `install.ps1` to also install `google-colab-cli` inside WSL2).

- **Linux / macOS:**

  ```sh
  curl -fsSL https://raw.githubusercontent.com/lioxiow/colab-agent/main/install.sh | sh
  ```

  From a local checkout, run `./install.sh` (optional flags: `--cli-only`, `--with-colab`, `--no-shortcut`).

- **Standalone Windows `.exe`:**

  A single-file Windows executable bundling the desktop app, CLI and Python runtime can be built locally with:

  ```powershell
  python -m pip install -e ".[desktop,packaging]"
  python scripts/build_exe.py --check
  ```

  The `Build Windows Executable` GitHub Actions workflow (`.github/workflows/build-windows-exe.yml`) also builds `ColabAgent-windows-x64.exe` automatically on releases and manual dispatch.

### Manual installation

Install [Python 3.11 or later](https://www.python.org/downloads/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). To install the published desktop version without cloning the repository, run

```sh
uv tool install "colab-agent[desktop] @ https://github.com/lioxiow/colab-agent/releases/download/v0.1/colab_agent-0.1-py3-none-any.whl"
colab-agent init
colab-agent doctor
```

<details>
<summary>Install from a source checkout</summary>

```sh
git clone https://github.com/lioxiow/colab-agent.git
cd colab-agent
uv tool install ".[desktop]"
colab-agent init
colab-agent doctor
```

</details>

If your terminal cannot find `colab-agent`, run `uv tool update-shell` and open a fresh terminal. Run `colab-agent init` once. It creates a private configuration and a random tunnel key in your home directory. It leaves an existing configuration untouched.

Windows uses Edge WebView2. For Linux and macOS, check the [pywebview requirements](https://pywebview.flowrl.com/guide/installation.html). For the terminal alone, use `uv tool install .` from the source checkout.

### Try a local model

1. Install [Ollama](https://ollama.com/download) and open a terminal in a trusted project.
2. Run `colab-agent-desktop`. Choose **This computer**, select **qwen2.5-coder:7b** and click **Start**. Ollama downloads missing weights.
3. Try `Explain @README.md and suggest one improvement. Wait for my approval before editing.`

The app shows the current step, elapsed time and download progress when available. Change models under **Model and compute**. Use **Paste a Hugging Face link** for a [public GGUF repository](https://huggingface.co/docs/hub/ollama) or a single GGUF file on its main branch.

## Connect Colab

**Bring your own Google account.** This project includes no shared account, OAuth credentials, Colab balance or hosted inference endpoint. The active [Google Colab CLI](https://github.com/googlecolab/google-colab-cli) session determines which account pays for compute.

On Linux or macOS, run these commands in your terminal. On Windows, run them **inside WSL2**, with uv installed there. Keep the desktop app on Windows.

```sh
uv tool install google-colab-cli
colab sessions
colab usage
```

Sign in with the intended Google account and verify your balance. Launch `colab-agent-desktop --google`, select an accelerator and a model, then click **Start**. Opening the window alone allocates no runtime. Try a small model such as Qwen 3.5 4B first.

> [!IMPORTANT]
> Colab runtimes can consume paid units. Read the [Colab usage restrictions](https://research.google.com/colaboratory/faq.html) and use only workloads and tunnels permitted by your plan. Availability varies. Click **Stop Colab** or run `colab-agent stop` to release compute. A runtime left running may continue to consume units.

The top-right counter refreshes every two minutes, after setup and after stopping. Click it to refresh immediately. A ≈ marks the previous reading after a failed refresh. To switch accounts, stop the old runtime first, run `colab logout`, then `colab sessions` and sign in again. Use separate OS and WSL user profiles on shared machines. Anyone using the same profile can inherit its CLI login, local settings and unencrypted chat history.

## Choose where the work runs

| Option | Model execution | What to know |
| --- | --- | --- |
| This computer | Local Ollama | Uses your RAM or GPU. No Colab units required. |
| Google Colab | Ollama on your runtime | Supports model changes, GPU selection and remote Python or shell tools. |
| Ollama Cloud | Ollama servers via your local client | Cloud entries require sign-in and confirmation. Ollama usage limits apply. |
| Custom endpoint | Your OpenAI-compatible server | Available from the CLI with `--endpoint`. Managed VM tools are disabled. |

The picker includes Qwen 4, Qwen 3.6 Coding, DeepSeek R1, DeepSeek Coder V2 and other models. The displayed sizes estimate downloads. Leave room for context and runtime overhead. Large models may exceed the capacity of a single GPU. Tool support varies by model.

## Everyday workflow

- **Review changes.** Ask mode shows file diffs and shell commands for approval. Workspace reads are automatic. Shell access runs with your permissions.
- **Resume work.** Search SQLite history by project, summarize a long chat or export it to Markdown or JSON.
- **Manage compute.** Check eligible GPUs, active Colab sessions and the automatic fallback order with `colab-agent gpus` (or `/gpus`), or select **Auto** (`--gpu AUTO`) to try eligible GPUs in order if Colab returns HTTP 502/503/504. The app checks live Colab sessions before reusing a saved tunnel. Switching models or accelerators can replace the VM and erase temporary files.
- **Use the terminal.** Run `colab-agent --no-colab` for local Ollama or `colab-agent --help` for commands. Running `colab-agent` without flags defaults to managed Colab.

Read the [user guide](docs/guide.md) for configuration, shortcuts and troubleshooting. Review the [security model](SECURITY.md) before sharing code with a model or enabling automated edits. The managed Ollama gateway uses a public Quick Tunnel with a bearer key. Prefer a private endpoint for sensitive projects.

## People and contributions

**Maintainer** · [@lioxiow](https://github.com/lioxiow)

**Project collaborator** · [@magellanrope-ui](https://github.com/magellanrope-ui)

[Contributions](CONTRIBUTING.md) and reproducible bug reports are welcome — browse [`good first issue`](https://github.com/lioxiow/colab-agent/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) or [`help wanted`](https://github.com/lioxiow/colab-agent/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22) to pick up a task. Read the [code of conduct](CODE_OF_CONDUCT.md), [release notes](CHANGELOG.md) and [MIT license](LICENSE).
