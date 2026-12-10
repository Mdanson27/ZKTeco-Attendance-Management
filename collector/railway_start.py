"""Supervise the private network, loopback bridge and collector in one container."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

def main():
    children=[]
    def stop(*_):
        for child in reversed(children):
            if child.poll() is None:child.terminate()
        raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    try:
        if not os.path.ismount("/data"):raise RuntimeError("Mount Railway persistent volume at /data")
        Path("/data/queue").mkdir(mode=0o700,exist_ok=True)
        children.append(subprocess.Popen(["/usr/local/bin/containerboot"]))
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            if children[0].poll() is not None:raise RuntimeError("Tailscale exited")
            status=subprocess.run(["tailscale","status","--json"],capture_output=True,timeout=10)
            if status.returncode==0:
                import json
                if json.loads(status.stdout).get("BackendState")=="Running":break
            time.sleep(2)
        else:raise RuntimeError("Tailscale not ready")
        children.append(subprocess.Popen([sys.executable,"-u","-m","collector.railway_bridge"]))
        children.append(subprocess.Popen([sys.executable,"-u","-m","collector.collector"]))
        while all(c.poll() is None for c in children):time.sleep(2)
        raise RuntimeError("A collector component exited")
    finally:
        for c in reversed(children):
            if c.poll() is None:c.terminate()
        for c in children:
            try:c.wait(timeout=10)
            except subprocess.TimeoutExpired:c.kill()

if __name__=="__main__":main()
