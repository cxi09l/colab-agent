# Colab Agent 0.1

The first public release brings the desktop interface and terminal assistant together. This project was vibe-coded with OpenAI Codex. Treat it as experimental and review the commands and edits it proposes.

## What you can do

- Run Ollama locally or connect a GPU through your own Google Colab account.
- Choose from the model catalog or paste a public Hugging Face GGUF link.
- Follow downloads, switch hardware, check remaining compute units and stop a runtime.
- Review changes, approve tools, search your local history and export chats.

## First run

Install the desktop extra and run `colab-agent init` once to generate a personal tunnel key. Run `colab-agent doctor` to check your setup. Follow the [installation guide](https://github.com/lioxiow/colab-agent#get-started) for local and Colab options.

## Known limitations

Google controls GPU availability and usage limits. Windows requires WSL2 for managed Colab. Local history is unencrypted. Switching runtimes can remove temporary files. Managed inference uses a public tunnel. Check the [security notes](https://github.com/lioxiow/colab-agent/blob/main/SECURITY.md) before running private workloads.
