import subprocess

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(args, **kwargs):
    return subprocess.run(args, creationflags=_FLAGS, **kwargs)


def popen(args, **kwargs):
    return subprocess.Popen(args, creationflags=_FLAGS, **kwargs)
