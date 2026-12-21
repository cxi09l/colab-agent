SCRIPT = r"""
import importlib.util
if importlib.util.find_spec("llama_cpp") is None or importlib.util.find_spec("sse_starlette") is None:
    build=dict(env)
    if shutil.which("nvcc"):
        build["CMAKE_ARGS"]="-DGGML_CUDA=on"
    subprocess.run([sys.executable,"-m","pip","install","-q","llama-cpp-python[server]"],check=True,env=build)
path=Path(model)
if model.startswith("https://"):
    path=root/(hashlib.sha256(model.encode()).hexdigest()+".gguf")
    if not path.exists():
        tmp=path.with_suffix(".part")
        urllib.request.urlretrieve(model,tmp)
        tmp.replace(path)
if not path.is_file():
    raise ValueError("Use a direct HTTPS GGUF URL or an existing VM file as the llama.cpp model")
args=[sys.executable,"-m","llama_cpp.server","--host","127.0.0.1","--port",str(port),
      "--model",str(path),"--model_alias",model,"--n_ctx",str(cfg["context_window"]),"--n_gpu_layers","-1"]
if cfg["api_key"] and cfg["api_key"]!="colab-local":
    args.extend(["--api_key",cfg["api_key"]])
server_log=launch("llama",args)
"""
