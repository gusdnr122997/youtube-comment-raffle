#!/usr/bin/env python3
"""유튜브 댓글 추첨기 로컬 서버 (Python 표준 라이브러리만 사용).

- 이 PC(127.0.0.1)에서만 접속할 수 있고, 앱 화면과 AI 서버 중계만 한다.
- AI 서버는 OpenAI 호환 API(vLLM, Ollama, OpenAI 등)면 된다. 설정은 앱의 "⚙ AI 서버"에서 하고 ai-config.json 에 저장한다.
- API 키는 여기서만 읽어서 붙인다. 브라우저로는 다시 보내지 않는다.

  python3 server.py            서버 실행
  python3 server.py --ensure   서버가 없으면 백그라운드로 띄우고 주소를 출력 (실행기가 사용)
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("RAFFLE_PORT", "8765"))
CONFIG = os.path.join(ROOT, "ai-config.json")
VLLM_ONLY = ("chat_template_kwargs", "repetition_penalty")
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


class AIError(Exception):
    def __init__(self, message, code=0):
        super().__init__(message)
        self.code = code


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """리다이렉트를 따라가다 API 키가 다른 서버로 넘어가지 않게 한다"""
    def redirect_request(self, *args):
        return None


opener = urllib.request.build_opener(NoRedirect)


def load_config():
    try:
        with open(CONFIG, encoding="utf-8-sig") as f:
            d = json.load(f)
        return {k: str(d.get(k) or "") for k in ("url", "model", "key")}
    except (OSError, ValueError, AttributeError):
        return {"url": "", "model": "", "key": ""}


def save_config(cfg):
    tmp = CONFIG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG)


def normalize_url(url):
    """http://주소:포트, .../v1, .../v1/chat/completions 를 모두 .../v1 형태로"""
    url = re.sub(r"/(chat/completions|models)$", "", url.strip().rstrip("/")).rstrip("/")
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.query or p.fragment:
        raise AIError("주소는 http://주소:포트/v1 형태로 입력하세요.")
    return url if p.path else url + "/v1"


def call_ai(cfg, path, body=None, timeout=90):
    headers = {"Content-Type": "application/json"}
    if cfg["key"]:
        headers["Authorization"] = "Bearer " + cfg["key"]
    data = None if body is None else json.dumps(body).encode("utf-8")
    try:
        req = urllib.request.Request(cfg["url"] + path, data=data, headers=headers)
        with opener.open(req, timeout=timeout) as res:
            return json.loads(res.read())
    except urllib.error.HTTPError as e:
        raise AIError("API 키가 거부되었습니다." if e.code in (401, 403) else "AI 서버 오류 (%d)" % e.code, e.code)
    except ValueError:
        raise AIError("OpenAI 호환 응답이 아닙니다. 주소를 확인하세요.")
    except Exception:
        raise AIError("AI 서버에 연결하지 못했습니다.")


def chat(cfg, body):
    body["model"] = cfg["model"]
    try:
        return call_ai(cfg, "/chat/completions", body)
    except AIError as e:
        # vLLM 전용 옵션을 모르는 서버면 표준 항목만으로 다시 시도
        extras = [k for k in VLLM_ONLY if k in body]
        if e.code not in (400, 422) or not extras:
            raise
        return call_ai(cfg, "/chat/completions", {k: v for k, v in body.items() if k not in extras})


def configure(new):
    """앱에서 받은 설정을 확인하고 저장. 키를 비우면 같은 주소일 때만 기존 키를 유지"""
    if not all(isinstance(new.get(k, ""), str) for k in ("url", "model", "key")):
        raise AIError("설정 형식이 잘못되었습니다.")
    old = load_config()
    if not new.get("url", "").strip():
        save_config({"url": "", "model": "", "key": ""})
        return
    cfg = {"url": normalize_url(new["url"]), "model": new.get("model", "").strip(), "key": new.get("key", "").strip()}
    if not cfg["key"] and cfg["url"] == old["url"]:
        cfg["key"] = old["key"]
    if not re.fullmatch(r"[\x21-\x7e]*", cfg["key"]):
        raise AIError("API 키에 쓸 수 없는 문자가 있습니다.")
    try:
        found = call_ai(cfg, "/models", timeout=15)
        ids = [m["id"] for m in found["data"]]
    except AIError as e:
        if e.code != 404 or not cfg["model"]:   # 모델 목록이 없는 서버는 모델 이름을 직접 적으면 허용
            raise
        ids = [cfg["model"]]
    except (KeyError, TypeError):
        raise AIError("OpenAI 호환 응답이 아닙니다. 주소를 확인하세요.")
    if not cfg["model"]:
        if len(ids) != 1:
            raise AIError("모델 이름을 입력하세요: " + ", ".join(ids[:10]))
        cfg["model"] = ids[0]
    elif cfg["model"] not in ids:
        raise AIError("없는 모델입니다. 사용 가능: " + ", ".join(ids[:10]))
    save_config(cfg)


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

    def status(self):
        cfg = load_config()   # 키 자체는 보내지 않고 있는지만 알려준다
        return {"app": "yt-raffle", "root": ROOT, "ai": bool(cfg["url"]),
                "url": cfg["url"], "model": cfg["model"], "hasKey": bool(cfg["key"])}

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
            return self.reply(200, self.status())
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
        if self.path not in ("/ai/chat", "/ai/config") or not json_type or not 0 < size <= MAX_BODY:
            self.close_connection = True
            return self.reply(400, {"error": "bad request"})
        try:
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.reply(400, {"error": "bad request"})
        try:
            if self.path == "/ai/config":
                configure(body)
                return self.reply(200, self.status())
            cfg = load_config()
            if not cfg["url"]:
                raise AIError("AI 서버가 설정되지 않았습니다.")
            self.reply(200, chat(cfg, body))
        except AIError as e:
            self.reply(502, {"error": str(e)})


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
