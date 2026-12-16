"""Exercise a frozen app through its loopback API using synthetic data only."""
import json
import os
import subprocess
import sys
import tempfile
import time
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_archive import PASSWORD, fixture


def check(app, parent):
    src = fixture(parent / "synthetic iOS", encrypted=True)
    env = dict(HOME=str(parent), PATH="/usr/bin:/bin:/usr/sbin:/sbin")
    proc = subprocess.Popen([app, "--no-browser"], cwd=parent, env=env, stdout=subprocess.PIPE, text=True)
    try:
        proc.stdout.readline()
        url = urlsplit(proc.stdout.readline().strip())
        assert url.hostname == "127.0.0.1"

        def post(action, **data):
            conn = HTTPConnection(url.netloc, timeout=20)
            try:
                conn.request("POST", url.path + "api/" + action, json.dumps(data),
                             {"Origin": "http://" + url.netloc, "Content-Type": "application/json"})
                response = conn.getresponse()
                assert response.status == 200, action
                return json.loads(response.read())
            finally:
                conn.close()

        post("import", source=str(src), dest=str(parent), password=PASSWORD)
        for _ in range(300):
            state = post("state")
            if not state["busy"]:
                break
            time.sleep(0.1)
        assert state.get("parsing") == "checked", state.get("error", "Timed out")
        assert len(post("messages")["items"]) == 6
        assert post("media")["items"]
        post("quit")
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        check(Path(sys.argv[1]).resolve(), Path(temp))
    print("Standalone archive import and viewer passed.")
