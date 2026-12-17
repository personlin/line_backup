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
    src = fixture(parent / "合成 iOS #1 50%", encrypted=True)
    if os.name == "nt":
        windows = os.environ["SystemRoot"]
        env = dict(SystemRoot=windows, WINDIR=windows, PATH=str(Path(windows) / "System32"),
                   USERPROFILE=str(parent), LOCALAPPDATA=str(parent), APPDATA=str(parent),
                   TEMP=str(parent), TMP=str(parent))
    else:
        env = dict(HOME=str(parent), PATH="/usr/bin:/bin:/usr/sbin:/sbin")
    proc = subprocess.Popen([app, "--no-browser"], cwd=parent, env=env, stdout=subprocess.PIPE, encoding="utf-8")
    try:
        proc.stdout.readline()
        url = urlsplit(proc.stdout.readline().strip())
        assert url.hostname == "127.0.0.1"
        conn = HTTPConnection(url.netloc, timeout=20)
        try:
            conn.request("GET", url.path)
            response = conn.getresponse()
            assert response.status == 200 and "拾光" in response.read().decode()
        finally:
            conn.close()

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

        def run(action, **params):
            post(action, **params)
            for _ in range(300):
                state = post("state")
                if not state["busy"]:
                    assert state.get("parsing") == "checked", state.get("error")
                    return state
                time.sleep(0.1)
            raise TimeoutError(action)

        assert post("state")["platform"] == sys.platform
        assert post("inspect", path=str(parent))["free"] > 0
        state = run("import", source=str(src), dest=str(parent), password=PASSWORD)
        assert len(post("messages")["items"]) == 6
        assert post("media")["items"]
        post("close")
        assert run("open", source=state["root"]).get("cached_at")
        assert "cached_at" not in run("verify")
        assert post("messages", q="海邊")["items"][0]["sender"] == "林小安"
        post("quit")
        assert proc.wait(timeout=30) == 0
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        check(Path(sys.argv[1]).resolve(), Path(temp))
    print("Standalone archive import and viewer passed.")
