import sys
from importlib.metadata import version

if sys.platform == "win32":
    import subprocess

    PROCESS_FLAGS = subprocess.CREATE_NO_WINDOW
else:
    PROCESS_FLAGS = 0

NAME = "colab-agent"
VERSION = version(NAME)
ENV = NAME.upper().replace("-", "_") + "_"
HOME = f"~/.{NAME}"
MARKER = ENV + "READY::"
