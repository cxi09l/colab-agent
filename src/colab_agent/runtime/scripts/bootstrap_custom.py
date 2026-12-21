SCRIPT = r"""
env.update(PORT=str(port),MODEL=model,API_KEY=cfg["api_key"])
if cfg["custom_script"]:
    script=root/("custom-"+hashlib.sha256(cfg["custom_script"].encode()).hexdigest()+cfg["suffix"])
    script.write_text(cfg["custom_script"],encoding="utf-8")
    cmd=[sys.executable if script.suffix==".py" else "bash",str(script)]
else:
    cmd=["bash","-lc",cfg["custom_command"]]
server_log=launch("custom",cmd)
"""
