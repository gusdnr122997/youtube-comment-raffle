#!/usr/bin/env python3
"""유튜브 댓글 추첨기 로컬 서버 (Python 표준 라이브러리만 사용).

- 이 PC(127.0.0.1)에서만 접속할 수 있고, 앱 화면과 AI 서버(vLLM) 중계만 한다.
- AI 토큰은 여기서만 읽어서 붙인다. 브라우저로는 보내지 않는다.

토큰을 찾는 순서: 환경변수 AI_TOKEN → 환경변수 AI_TOKEN_FILE → 이 폴더의 ai-token.txt → ../secrets/AI-SERVER-TOKEN
AI 서버 주소를 찾는 순서: 환경변수 AI_URL → 이 폴더의 ai-url.txt
  python3 server.py            서버 실행
  python3 server.py --ensure   서버가 없으면 백그라운드로 띄우고 주소를 출력 (실행기가 사용)
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("RAFFLE_PORT", "8765"))
IDLE_EXIT = 15 * 60          # 앱 창이 닫혀 이 시간 동안 요청이 없으면 스스로 종료
MAX_BODY = 512 * 1024
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/config.js": ("config.js", "text/javascript; charset=utf-8"),
    "/video-facts.js": ("video-facts.js", "text/javascript; charset=utf-8"),
}
HOSTS = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}
last_seen = time.monotonic()


def read_token():
    if os.environ.get("AI_TOKEN"):
        return os.environ["AI_TOKEN"].strip()
    for path in (os.environ.get("AI_TOKEN_FILE"), os.path.join(ROOT, "ai-token.txt"),
                 os.path.join(ROOT, "..", "secrets", "AI-SERVER-TOKEN")):
        if path:
            try:
                with open(path, encoding="utf-8-sig") as f:
                    token = f.read().strip()
                if token:
                    return token
            except OSError:
                pass
    return ""


def read_url():
    url = os.environ.get("AI_URL", "")
    if not url:
        try:
            with open(os.path.join(ROOT, "ai-url.txt"), encoding="utf-8-sig") as f:
                url = f.read()
        except OSError:
            pass
    return url.strip().rstrip("/")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        # 다른 웹사이트가 이 중계를 몰래 쓰지 못하게 Host/Origin 을 확인
        global last_seen
        origin = self.headers.get("Origin")
        ok = self.headers.get("Host") in HOSTS and (
            origin is None or origin in {"http://" + h for h in HOSTS})
        if ok:
            last_seen = time.monotonic()
        else:
            self.close_connection = True
            self.reply(403, {"error": "forbidden"})
        return ok

    def do_GET(self):
        if not self.allowed():
            return
        path = self.path.split("?")[0]
        if path == "/ai/status":
            return self.reply(200, {"app": "yt-raffle", "root": ROOT, "ai": bool(read_token() and read_url())})
        if path in STATIC:
            name, ctype = STATIC[path]
            try:
                with open(os.path.join(ROOT, name), "rb") as f:
                    return self.reply(200, f.read(), ctype)
            except OSError:
                pass
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed():
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        json_type = (self.headers.get("Content-Type") or "").startswith("application/json")
        if self.path != "/ai/chat" or not json_type or not 0 < size <= MAX_BODY:
            self.close_connection = True
            return self.reply(400, {"error": "bad request"})
        body = self.rfile.read(size)
        token, url = read_token(), read_url()
        if not token or not url:
            return self.reply(503, {"error": "AI 서버 주소나 토큰이 설정되지 않았습니다."})
        req = urllib.request.Request(url + "/v1/chat/completions", data=body, headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + token})
        try:
            with urllib.request.urlopen(req, timeout=90) as res:
                status, out = res.status, res.read()
        except urllib.error.HTTPError as e:
            msg = "AI 토큰이 거부되었습니다." if e.code in (401, 403) else "AI 서버 오류 (%d)" % e.code
            status, out = 502, {"error": msg}
        except Exception:
            status, out = 502, {"error": "AI 서버에 연결하지 못했습니다."}
        self.reply(status, out)


def running():
    """이 폴더의 앱 서버가 이미 떠 있는지"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/ai/status" % PORT, timeout=1) as r:
            d = json.load(r)
        return d.get("app") == "yt-raffle" and d.get("root") == ROOT
    except Exception:
        return False


def ensure():
    if not running():
        opts = {"creationflags": 0x00000008 | 0x00000200} if os.name == "nt" else {"start_new_session": True}
        subprocess.Popen([sys.executable, os.path.abspath(__file__)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **opts)
        for _ in range(50):
            time.sleep(0.1)
            if running():
                break
        else:
            return 1
    print("http://127.0.0.1:%d/" % PORT)
    return 0


def main():
    if "--ensure" in sys.argv:
        return ensure()
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    httpd.daemon_threads = True

    def watchdog():
        while time.monotonic() - last_seen < IDLE_EXIT:
            time.sleep(10)
        httpd.shutdown()

    threading.Thread(target=watchdog, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
