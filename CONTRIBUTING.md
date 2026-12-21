# Contributing

Create a Python 3.11+ virtual environment, activate it, and run

```sh
python -m pip install -e ".[dev]"
ruff format .
ruff format --check .
ruff check .
mypy src tests
pytest -v
colab-agent --help
colab-agent doctor
```

Tests use temporary home directories, an in-process loopback HTTP server, mocked tunnel health and a fake VM. Keep tests independent of accounts, accelerators, internet access and user configuration.

## Extending the runtime

Implement all async methods in `runtime/base.py` for a new ColabAdapter. Keep session IDs explicit, preserve exit status and diagnostics, and handle missing dependencies. Extend the configuration literal and CLI adapter selection. Exercise creation, reuse, recovery, cancellation and release with a fake adapter.

For a new server profile, add its VM program in `runtime/scripts`, register it and its health route in `runtime/profiles.py`, extend the profile type, and update CLI and slash help. Use the shared launch helper, bind the configured port, expose OpenAI chat completions and assign server_log. The common tunnel program emits the readiness marker. Compile the generated program in tests and include a failed boot case.

Keep changes focused. Document user-visible choices in English. Never include a live tunnel, credentials, private prompts or session databases in a pull request.
