import json
import re
from typing import Any

from ..constants import MARKER

URL_PATTERN = r"https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com"


def parse_ready(output: str) -> dict[str, Any]:
    for line in reversed(output.splitlines()):
        if MARKER not in line:
            continue
        data = json.loads(line.split(MARKER, 1)[1])
        if not isinstance(data, dict) or not re.fullmatch(
            URL_PATTERN, str(data.get("tunnel_url", ""))
        ):
            raise ValueError("Invalid Quick Tunnel URL")
        if (
            not all(isinstance(data.get(k), str) and data[k] for k in ("model", "gpu", "profile"))
            or not isinstance(data.get("port"), int)
            or not 1 <= data["port"] <= 65535
        ):
            raise ValueError("Invalid runtime metadata")
        return data
    raise ValueError("No readiness marker returned by Colab: " + output[-600:])


# Source embedded in the VM program. Use a private directory per port and
# verify process start times before reusing a pid across notebook executions.
COMMON = r"""
import hashlib,json,os,re,shutil,subprocess,sys,time,urllib.request
from pathlib import Path
port=cfg["port"]
model=cfg["model"]
host="http://127.0.0.1:"+str(port)
root=Path("/tmp/colab-agent-"+str(port))
root.mkdir(exist_ok=True,mode=0o700)
env=dict(os.environ)
def launch(name,cmd):
    state=root/(name+".json")
    log=root/(name+".log")
    signature=hashlib.sha256(repr(cmd).encode()).hexdigest()
    if state.exists():
        pid,start,old=json.loads(state.read_text())
        proc=Path(f"/proc/{pid}/stat")
        if proc.exists() and proc.read_text().split()[21]==start and proc.read_text().split()[2]!="Z":
            if old!=signature:
                raise RuntimeError("Port occupied by a different configuration. Restart the runtime.")
            return log
    with log.open("wb") as fd:
        child=subprocess.Popen(cmd,stdout=fd,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
            start_new_session=True,env=env)
    start=Path(f"/proc/{child.pid}/stat").read_text().split()[21]
    state.write_text(json.dumps([child.pid,start,signature]))
    return log

def wait_http(path,log):
    deadline=time.monotonic()+cfg["timeout"]
    while time.monotonic()<deadline:
        try:
            request=urllib.request.Request(host+path,headers={"Authorization":"Bearer "+cfg["api_key"]})
            with urllib.request.urlopen(request,timeout=4) as response:
                return response.read()
        except OSError:
            time.sleep(1)
    raise RuntimeError("Server unavailable: "+log.read_text(errors="replace")[-1200:])
"""


def tunnel_script() -> str:
    return r"""
wait_http(cfg["health"],server_log)
binary=shutil.which("cloudflared")
if not binary:
    binary="/usr/local/bin/cloudflared"
    arch={"x86_64":"amd64","aarch64":"arm64"}[os.uname().machine]
    tmp=binary+".tmp"
    urllib.request.urlretrieve("https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-"+arch,tmp)
    os.chmod(tmp,0o755)
    os.replace(tmp,binary)
log=launch("tunnel",[binary,"tunnel","--url",host])
deadline=time.monotonic()+cfg["timeout"]
while time.monotonic()<deadline:
    match=re.search(url_pattern,log.read_text(errors="replace"))
    if match:
        break
    time.sleep(1)
else:
    raise RuntimeError("Tunnel startup failed: "+log.read_text(errors="replace")[-800:])
gpu="CPU"
if shutil.which("nvidia-smi"):
    gpu=subprocess.check_output(["nvidia-smi","--query-gpu=name","--format=csv,noheader"],text=True).splitlines()[0]
print(marker+json.dumps(dict(tunnel_url=match.group(),port=port,gpu=gpu,model=model,profile=cfg["profile"])),flush=True)
"""
