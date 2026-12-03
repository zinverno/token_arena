"""A candidate sees only test inputs. The parent checks the expected outputs."""

import functools
import json
import os
import shutil
import subprocess
import tempfile
import uuid

RUNNER = """import json,sys
print("ARENA_READY",flush=True)
source, inputs = json.load(sys.stdin)
namespace = {}
exec(compile(source, '<solution>', 'exec'), namespace)
print(json.dumps([namespace['solve'](item) for item in inputs], allow_nan=False))
"""
IMAGE = "python:3.12-alpine"


class SandboxUnavailable(RuntimeError):
    pass


@functools.lru_cache(maxsize=1)
def runtime():
    if shutil.which("docker"):
        r = subprocess.run(
            ["docker", "image", "inspect", IMAGE], capture_output=True, timeout=6
        )
        if r.returncode == 0:
            return "docker"
    if shutil.which("bwrap") and shutil.which("systemd-run"):
        probe = subprocess.run(
            command("bubblewrap", "arena-probe-" + uuid.uuid4().hex, "print(42)"),
            capture_output=True,
            timeout=10,
        )
        if probe.returncode == 0 and probe.stdout.strip() == b"42":
            return "bubblewrap"
    raise SandboxUnavailable(
        "Требуется Docker с python:3.12-alpine либо Bubblewrap и systemd --user"
    )


def command(engine, name, runner=RUNNER):
    if engine == "docker":
        return [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--name",
            name,
            "--network=none",
            "--read-only",
            "--pids-limit=12",
            "--cpus=1",
            "--memory=128m",
            "--memory-swap=128m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=65534:65534",
            "--ulimit",
            "fsize=131072:131072",
            "--log-driver=none",
            "-i",
            IMAGE,
            "python",
            "-IS",
            "-c",
            runner,
        ]
    return [
        "systemd-run",
        "--user",
        "--quiet",
        "--wait",
        "--pipe",
        "--collect",
        "--unit",
        name,
        "-p",
        "MemoryMax=128M",
        "-p",
        "MemorySwapMax=0",
        "-p",
        "TasksMax=12",
        "-p",
        "CPUQuota=100%",
        "-p",
        "LimitFSIZE=131072",
        "-p",
        "RuntimeMaxSec=4",
        "-p",
        "NoNewPrivileges=yes",
        "bwrap",
        "--unshare-all",
        "--unshare-user",
        "--disable-userns",
        "--cap-drop",
        "ALL",
        "--die-with-parent",
        "--new-session",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--clearenv",
        "/usr/bin/python3",
        "-IS",
        "-c",
        runner,
    ]


@functools.lru_cache(maxsize=128)
def execute(source, inputs_json):
    engine = runtime()
    name = "token-arena-" + uuid.uuid4().hex
    # Cap stdout before it reaches host memory, including Docker's client pipe.
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(
            command(engine, name),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        import selectors
        import time

        try:
            proc.stdin.write(json.dumps([source, json.loads(inputs_json)]).encode())
            proc.stdin.close()
            end = time.monotonic() + 9
            with selectors.DefaultSelector() as watch:
                watch.register(proc.stdout, selectors.EVENT_READ)
                while time.monotonic() < end and watch.select(
                    max(0, end - time.monotonic())
                ):
                    chunk = os.read(proc.stdout.fileno(), 8192)
                    if not chunk:
                        break
                    out.write(chunk)
                    if out.tell() > 131072:
                        return None
            code = proc.wait(timeout=max(0.01, end - time.monotonic()))
            out.seek(0)
            if out.readline() != b"ARENA_READY\n":
                raise SandboxUnavailable("Контейнер не запустил проверяющий процесс")
            return None if code else json.load(out)
        except BrokenPipeError:
            raise SandboxUnavailable("Контейнер прекратил приём задания") from None
        except subprocess.TimeoutExpired:
            out.seek(0)
            if out.readline() != b"ARENA_READY\n":
                raise SandboxUnavailable("Истекло время запуска контейнера") from None
            return None
        except (ValueError, UnicodeError, RecursionError):
            return None
        finally:
            if proc.poll() is None:
                proc.kill()
                subprocess.run(
                    ["docker", "rm", "-f", name]
                    if engine == "docker"
                    else ["systemctl", "--user", "stop", name],
                    capture_output=True,
                    timeout=10,
                )
                proc.wait()
