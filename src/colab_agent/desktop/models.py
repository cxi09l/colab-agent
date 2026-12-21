import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx

from ..constants import PROCESS_FLAGS

Progress = Callable[[str, int | None], None]
PART = r"[a-zA-Z0-9_][a-zA-Z0-9._-]*"


def is_cloud_model(name: str) -> bool:
    return name.lower().endswith((":cloud", "-cloud"))


def model_name(value: str) -> str:
    """Convert public Hub repository and GGUF file links to Ollama names."""
    value = value.strip()
    if value.startswith(("huggingface.co/", "hf.co/")):
        value = "https://" + value
    if value.startswith("https://"):
        url = urlsplit(value)
        if url.netloc not in ("huggingface.co", "hf.co") or url.query not in (
            "",
            "download=true",
            "download=1",
        ):
            raise ValueError("Use a public huggingface.co URL without a token.")
        parts = unquote(url.path.strip("/")).split("/")
        if len(parts) == 2:
            repo = "/".join(parts)
        elif len(parts) == 4 and parts[2:] == ["tree", "main"]:
            repo = "/".join(parts[:2])
        elif (
            len(parts) == 5
            and parts[2] in ("blob", "resolve")
            and parts[3] == "main"
            and parts[4].lower().endswith(".gguf")
        ):
            repo = "/".join(parts[:2]) + ":" + parts[4]
        else:
            raise ValueError(
                "Select a GGUF repository or a .gguf file at the root of the main branch."
            )
        if not re.fullmatch(rf"{PART}/{PART}(?::{PART})?", repo):
            raise ValueError("Invalid Hugging Face repository name.")
        return "hf.co/" + repo
    if not re.fullmatch(rf"(?:{PART}/)?{PART}(?::{PART})?", value) or len(value) > 240:
        raise ValueError("Enter an Ollama model name or a Hugging Face GGUF URL.")
    return value


async def validate_hub(name: str) -> None:
    if not name.startswith("hf.co/"):
        return
    repo, _, tag = name[6:].partition(":")
    async with httpx.AsyncClient(follow_redirects=True, timeout=20) as client:
        response = await client.get("https://huggingface.co/api/models/" + repo)
        if response.status_code in (401, 403, 404):
            raise ValueError("Repository missing or private. Select a public GGUF repository.")
        response.raise_for_status()
        files = [item["rfilename"].lower() for item in response.json()["siblings"]]
        if not any(f.endswith(".gguf") for f in files):
            raise ValueError("No GGUF files found. Look for a GGUF version of the model.")
        if tag.lower().endswith(".gguf") and tag.lower() not in files:
            raise ValueError("GGUF file missing from this repository.")


def executable() -> str:
    binary = shutil.which("ollama")
    if binary:
        return binary
    candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    if candidate.is_file():
        return str(candidate)
    raise RuntimeError("Install Ollama on this computer and try again.")


async def installed(port: int) -> list[str]:
    async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
        response = await client.get(f"http://127.0.0.1:{port}/api/tags")
        response.raise_for_status()
        return [item["name"] for item in response.json()["models"]]


async def prepare_local(port: int, name: str, progress: Progress) -> None:
    cloud = is_cloud_model(name)
    signin = "Run “ollama signin” on this computer and try again."
    progress("Connecting to Ollama", None)
    try:
        models = await installed(port)
    except httpx.ConnectError:
        progress("Starting Ollama", None)
        await asyncio.to_thread(
            subprocess.Popen,
            [executable(), "serve"],
            env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=PROCESS_FLAGS,
            start_new_session=sys.platform != "win32",
        )
        for _ in range(60):
            await asyncio.sleep(0.5)
            try:
                models = await installed(port)
                break
            except (httpx.ConnectError, httpx.TimeoutException):
                continue
        else:
            raise RuntimeError("Ollama is unreachable. Check the local port.")
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}", timeout=600, trust_env=False
    ) as client:
        if name not in models and name + ":latest" not in models:
            progress("Connecting to Ollama Cloud" if cloud else "Downloading model", None)
            async with client.stream(
                "POST", "/api/pull", json={"model": name, "stream": True}
            ) as response:
                if cloud and response.status_code in (401, 403):
                    raise ValueError(signin)
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise ValueError(data["error"])
                    total = data.get("total")
                    if total:
                        progress("Downloading file", int(100 * data.get("completed", 0) / total))
                    else:
                        progress(
                            "Verifying model"
                            if "verifying" in data.get("status", "")
                            else "Preparing model",
                            None,
                        )
        if cloud:
            progress("Checking Ollama Cloud model", None)
            result = await client.post("/api/show", json={"model": name})
            if result.status_code in (401, 403):
                raise ValueError(signin)
        else:
            progress("Loading model into memory", None)
            result = await client.post(
                "/api/generate",
                json={
                    "model": name,
                    "stream": False,
                    "prompt": "Hi",
                    "options": {"num_predict": 1},
                },
            )
        if result.is_error:
            raise RuntimeError(result.json().get("error", "Ollama could not load this model."))
        result.raise_for_status()
