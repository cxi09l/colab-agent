GATEWAY = r"""
import hmac
import http.client
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

expected = ("Bearer " + os.environ.pop("AGENT_BEARER")).encode()
port = int(os.environ["AGENT_PORT"])

class Handler(BaseHTTPRequestHandler):
    def handle_model(self):
        auth = self.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(auth, expected):
            self.send_error(401)
            return
        if (self.command, self.path) not in {
            ("GET", "/api/tags"), ("GET", "/v1/models"), ("POST", "/v1/chat/completions")
        }:
            self.send_error(404)
            return
        size = self.headers.get("Content-Length", "0")
        if not size.isdecimal() or len(size)>8 or int(size)>8_388_608:
            self.send_error(413)
            return
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
        try:
            conn.request(self.command,self.path,self.rfile.read(int(size)),{"Content-Type":"application/json"})
            response=conn.getresponse()
            body=response.read()
            self.send_response(response.status)
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (OSError,http.client.HTTPException):
            self.send_error(502)
        finally:
            conn.close()

    do_GET = do_POST = handle_model

server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(server.server_port,flush=True)
server.serve_forever()
"""

SCRIPT = (
    "gateway_source="
    + repr(GATEWAY)
    + "\n"
    + r"""
if not shutil.which("ollama"):
    if not shutil.which("zstd"):
        subprocess.run(["apt-get","update","-qq"],check=True)
        subprocess.run(["apt-get","install","-y","zstd"],check=True)
    subprocess.run(["bash","-o","pipefail","-c","curl -fsSL https://ollama.com/install.sh | sh"],check=True)
secured=cfg["api_key"] not in ("","colab-local")
address="127.0.0.1" if secured else "0.0.0.0"
env.update(OLLAMA_HOST=address+":"+str(port),OLLAMA_CONTEXT_LENGTH=str(cfg["context_window"]))
server_log=launch("ollama",["ollama","serve"])
tags=json.loads(wait_http("/api/tags",server_log))
if model not in {item["name"] for item in tags["models"]}:
    print("COLAB_AGENT_PROGRESS::pull",flush=True)
    request=urllib.request.Request(host+"/api/pull",data=json.dumps({"model":model,"stream":True}).encode(),headers={"Content-Type":"application/json"})
    previous=None
    with urllib.request.urlopen(request,timeout=600) as response:
        for line in response:
            entry=json.loads(line)
            if entry.get("error"):
                raise RuntimeError(entry["error"])
            if entry.get("total"):
                percent=100*entry.get("completed",0)//entry["total"]
                if percent!=previous:
                    print("COLAB_AGENT_PROGRESS::pull "+str(percent),flush=True)
                    previous=percent
print("COLAB_AGENT_PROGRESS::load",flush=True)
request=urllib.request.Request(host+"/api/generate",data=json.dumps({"model":model,"prompt":"Hi","stream":False,"options":{"num_predict":1}}).encode(),headers={"Content-Type":"application/json"})
with urllib.request.urlopen(request,timeout=600) as response:
    warmup=json.load(response)
    if warmup.get("error"):
        raise RuntimeError(warmup["error"])
print("COLAB_AGENT_PROGRESS::tunnel",flush=True)
if secured:
    env.update(AGENT_BEARER=cfg["api_key"],AGENT_PORT=str(port))
    gateway_log=launch("gateway",[sys.executable,"-c",gateway_source])
    env.pop("AGENT_BEARER")
    for attempt in range(100):
        lines=gateway_log.read_text().splitlines()
        if lines and lines[0].isdigit():
            host="http://127.0.0.1:"+lines[0]
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("Authenticated Ollama gateway did not start")
"""
)
