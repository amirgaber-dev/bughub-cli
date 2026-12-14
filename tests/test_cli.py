"""The CLI on any machine (Linux, macOS, Windows; Python 3.8+), standard library only.

A small fake hub on 127.0.0.1 answers the developer API, and the installed `bugs` command (or `python -m bughub_cli`)
runs the whole loop against it: login, init, pull, next, fixed, with Arabic everywhere and a console that is not UTF-8
(cp1252, as on most Windows machines).

    python -m unittest discover -s tests -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

KEY = "bh_test_key"
TITLE = "الزر لا يستجيب في صفحة الدفع"
# a real answer of the hub's developer API (GET /api/dev/v1/reports?id=), with made-up words
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.json"), encoding="utf-8") as _f:
    REPORT = json.load(_f)


class Hub(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def send(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path.startswith("/files/"):
            return self.send(200, b"\x89PNG fake", "image/png")
        if self.headers.get("Authorization") != "Bearer " + KEY:
            return self.send(401, {"message": "bad key"})
        Hub.seen.append(("GET", u.path, parse_qs(u.query)))
        if u.path == "/api/dev/v1/me":
            return self.send(200, {"data": {"name": "سارة المطوّرة", "projects": [{"project": "demo", "parts": ["android", "backend"]}]}})
        if u.path == "/api/dev/v1/reports":
            return self.send(200, {"data": [json.loads(json.dumps(REPORT))]})
        self.send(404, {"message": "no route"})

    def do_POST(self):
        u = urlparse(self.path)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        Hub.seen.append(("POST", u.path, body))
        if u.path == "/api/dev/v1/reports/42/fixed":
            return self.send(200, {"data": {"id": 42, "status": "fixed"}})
        self.send(404, {"message": "no route"})


class CliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Hub)
        cls.url = "http://127.0.0.1:%d" % cls.server.server_port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.repo = tempfile.mkdtemp()
        Hub.seen = []

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.repo, ignore_errors=True)

    def bugs(self, *args, encoding="cp1252", config=True):
        """Run the CLI as a user would, in a console that is not UTF-8 (the Windows default)."""
        env = dict(os.environ, PYTHONIOENCODING=encoding, HOME=self.home, USERPROFILE=self.home)
        env.pop("PYTHONUTF8", None)
        if config:
            env["BUGHUB_CONFIG"] = os.path.join(self.home, ".bughub")
        else:
            env.pop("BUGHUB_CONFIG", None)
        exe = shutil.which("bugs") if os.environ.get("BUGS_INSTALLED") else None   # CI: the command pip installed
        if not exe:
            env["PYTHONPATH"] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cmd = [exe] if exe else [sys.executable, "-m", "bughub_cli"]
        p = subprocess.run(cmd + list(args), cwd=self.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def test_version_and_help_of_every_command(self):
        import bughub_cli
        code, out, err = self.bugs("--version")
        self.assertEqual(code, 0, err)
        self.assertIn("bugs " + bughub_cli.VERSION, out + err)
        for c in ("login", "init", "pull", "next", "timeline", "fixed", "transfer", "request", "done", "reject", "reply", "released", "open", "mcp"):
            code, out, err = self.bugs(c, "-h")
            self.assertEqual(code, 0, c + ": " + err)

    def test_the_key_lives_in_the_users_home_on_every_system(self):
        code, out, err = self.bugs("login", "--url=" + self.url, "--key=" + KEY, config=False)
        self.assertEqual(code, 0, err)
        path = os.path.join(self.home, ".bughub")   # ~/.bughub, %USERPROFILE%\.bughub on Windows
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"url": self.url, "key": KEY})
        if os.name == "posix":
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_the_whole_loop_in_arabic_on_a_cp1252_console(self):
        code, out, err = self.bugs("login", "--url=" + self.url + "/", "--key=" + KEY)
        self.assertEqual(code, 0, err)
        self.assertIn("سارة المطوّرة", out)
        self.assertIn("demo [android,backend]", out)

        code, out, err = self.bugs("init", "--project=demo", "--part=android", "--test=echo ok")
        self.assertEqual(code, 0, err)
        with open(os.path.join(self.repo, ".bughub.json"), encoding="utf-8") as f:
            conf = json.load(f)
        self.assertEqual((conf["project"], conf["part"]), ("demo", "android"))
        self.assertNotIn(KEY, json.dumps(conf))   # never the key in the project

        code, out, err = self.bugs("pull", "--id=42")
        self.assertEqual(code, 0, err)
        self.assertIn(TITLE, out)
        d = os.path.join(self.repo, "bugs", "42")
        with open(os.path.join(d, "REPORT.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertIn(TITLE, md)
        self.assertIn("لا شيء يحدث", md)
        self.assertTrue(os.path.isfile(os.path.join(d, "FIX.md")))
        self.assertTrue(os.path.isfile(os.path.join(d, "images", "7-شاشة.png")) or any(n.startswith("7-") for n in os.listdir(os.path.join(d, "images"))))

        code, out, err = self.bugs("next")
        self.assertEqual(code, 0, err)
        self.assertIn("#42 " + TITLE, out)
        self.assertIn(os.path.join("bugs", "42", "REPORT.md"), out)
        q = [s for s in Hub.seen if s[1] == "/api/dev/v1/reports"][-1][2]
        self.assertEqual((q["project"], q["part"], q["status"]), (["demo"], ["android"], ["open"]))

        code, out, err = self.bugs("pull", "--part=all")
        self.assertEqual(code, 0, err)
        q = [s for s in Hub.seen if s[1] == "/api/dev/v1/reports"][-1][2]
        self.assertNotIn("part", q)   # every part of the project

        code, out, err = self.bugs("fixed", "42", "--note=أصلحت زر الدفع", "--commit=abc123")
        self.assertEqual(code, 0, err)
        self.assertIn("#42 is now fixed", out)
        body = [s for s in Hub.seen if s[1] == "/api/dev/v1/reports/42/fixed"][-1][2]
        self.assertEqual((body["note"], body["commit"]), ("أصلحت زر الدفع", "abc123"))

    def test_a_wrong_key_says_so(self):
        code, out, err = self.bugs("login", "--url=" + self.url, "--key=bh_wrong")
        self.assertNotEqual(code, 0)
        self.assertIn("401", err)


if __name__ == "__main__":
    unittest.main()
