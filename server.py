#!/usr/bin/env python3
"""유튜브 댓글 추첨기 로컬 서버 (Python 표준 라이브러리만 사용).

- 이 PC(127.0.0.1)에서만 접속할 수 있고, 앱 화면과 AI 서버 중계만 한다.
- AI 서버는 OpenAI 호환 API(vLLM, OpenAI, Claude, Gemini 등)면 된다. 설정은 앱의 "⚙ AI 서버"에서 하고 ai-config.json 에 저장한다.
- API 키는 여기서만 읽어서 붙인다. 브라우저로는 다시 보내지 않는다.

  python3 server.py            서버 실행
  python3 server.py --ensure   서버가 없으면 백그라운드로 띄우고 주소를 출력 (실행기가 사용)
"""
import hashlib
import json
import os
import random
import re
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("RAFFLE_PORT", "8765"))
CONFIG = os.path.join(ROOT, "ai-config.json")
FIELDS = ("url", "model", "key", "profile")
DEFAULT_PATH = {"generativelanguage.googleapis.com": "/v1beta/openai"}   # 나머지는 /v1
IDLE_EXIT = 15 * 60          # 앱 창이 닫혀 이 시간 동안 요청이 없으면 스스로 종료
MAX_BODY = 8 * 1024 * 1024   # 영상 화면 여러 장 포함
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/config.js": ("config.js", "text/javascript; charset=utf-8"),
    "/prompts.js": ("prompts.js", "text/javascript; charset=utf-8"),
    "/video-facts.js": ("video-facts.js", "text/javascript; charset=utf-8"),
}
with open(os.path.abspath(__file__), "rb") as _f:
    BUILD = hashlib.sha256(_f.read()).hexdigest()[:12]   # 업데이트 뒤 이전 서버가 남아 있는지 구분
HOSTS = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}
last_seen = time.monotonic()


class AIError(Exception):
    def __init__(self, message, code=0, models=()):
        super().__init__(message)
        self.code = code
        self.models = list(models)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """리다이렉트를 따라가다 API 키가 다른 서버로 넘어가지 않게 한다"""
    def redirect_request(self, *args):
        return None


opener = urllib.request.build_opener(NoRedirect)


def load_config():
    try:
        with open(CONFIG, encoding="utf-8-sig") as f:
            d = json.load(f)
        return {k: str(d.get(k) or "") for k in FIELDS}
    except (OSError, ValueError, AttributeError):
        return dict.fromkeys(FIELDS, "")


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
    return url if p.path else url + DEFAULT_PATH.get(p.hostname, "/v1")


def error_detail(e, key):
    """서버가 알려준 오류 이유를 짧게 (키가 섞여 있으면 가림)"""
    try:
        d = json.loads(e.read(20000))
        d = d[0] if isinstance(d, list) else d
        err = d.get("error", d)
        text = str(err.get("message") or "") if isinstance(err, dict) else str(err)
    except Exception:
        return ""
    return " ".join((text.replace(key, "***") if key else text).split())[:200]


def call_ai(cfg, path, body=None, timeout=180, retries=4):
    headers = {"Content-Type": "application/json", "User-Agent": "comment-raffle"}
    if cfg["key"]:
        headers["Authorization"] = "Bearer " + cfg["key"]
    data = None if body is None else json.dumps(body).encode("utf-8")
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(cfg["url"] + path, data=data, headers=headers)
            with opener.open(req, timeout=timeout) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 529) and attempt < retries:   # 사용량 제한·과부하는 기다렸다 다시
                try:
                    wait = float(e.headers.get("Retry-After") or "")
                except ValueError:
                    wait = 2 ** (attempt + 1)
                if wait <= 60:
                    time.sleep(max(1, wait) + random.random())
                    continue
            detail = error_detail(e, cfg["key"])
            if e.code in (401, 403) or "api key" in detail.lower():
                raise AIError("API 키가 거부되었습니다.", 401)
            if e.code == 429:
                raise AIError("AI 서버 사용량 한도를 넘었습니다. " + detail, 429)
            raise AIError("AI 서버 오류 (%d) %s" % (e.code, detail), e.code)
        except ValueError:
            raise AIError("OpenAI 호환 응답이 아닙니다. 주소를 확인하세요.")
        except Exception:
            raise AIError("AI 서버에 연결하지 못했습니다.")


def strip_lengths(schema):
    """글자 수 제한은 지원하지 않는 서버가 있어 뺀다"""
    if isinstance(schema, dict):
        return {k: strip_lengths(v) for k, v in schema.items() if k != "maxLength"}
    return schema


def build_body(cfg, q):
    """서버 종류(profile)에 맞는 요청 만들기
    vllm      추론 켜기/끄기, 반복 억제 등 vLLM 옵션 사용
    standard  최신 표준 항목만 (OpenAI, Claude, Gemini). temperature 는 거부하는 모델이 있어 보내지 않음
    legacy    max_completion_tokens 를 모르는 서버
    """
    think, attempt = bool(q.get("think")), int(q.get("attempt") or 0)
    vllm = cfg["profile"] == "vllm"
    user = q["user"]
    if q.get("images"):   # 시각과 화면을 번갈아 붙인다
        user = [{"type": "text", "text": user}]
        for x in q["images"]:
            user += [{"type": "text", "text": x["label"]}, {"type": "image_url", "image_url": {"url": x["data"]}}]
    body = {
        "model": cfg["model"],
        "messages": [{"role": "system", "content": q["system"]}, {"role": "user", "content": user}],
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "result", "strict": True, "schema": q["schema"] if vllm else strip_lengths(q["schema"])}},
    }
    if vllm:
        body.update(temperature=attempt * 0.2, max_tokens=8000 if q.get("long") else 4000 if think else 500,
                    repetition_penalty=1.1 if attempt else 1, chat_template_kwargs={"enable_thinking": think})
    elif cfg["profile"] == "legacy":
        body["max_tokens"] = 8000 if q.get("long") else 4000
    else:
        body["max_completion_tokens"] = 16000   # 추론 토큰까지 포함한 상한
    return body


def valid_images(images):
    return isinstance(images, list) and len(images) <= 30 and all(
        isinstance(x, dict) and isinstance(x.get("label"), str) and isinstance(x.get("data"), str)
        and x["data"].startswith("data:image/jpeg;base64,") for x in images)


def chat(cfg, q, **kw):
    if not (isinstance(q.get("system"), str) and isinstance(q.get("user"), str) and isinstance(q.get("schema"), dict)
            and valid_images(q.get("images") or [])):
        raise AIError("요청 형식이 잘못되었습니다.")
    d = call_ai(cfg, "/chat/completions", build_body(cfg, q), **kw)
    try:
        content = d["choices"][0]["message"].get("content")
    except (KeyError, IndexError, TypeError, AttributeError):
        raise AIError("OpenAI 호환 응답이 아닙니다. 주소를 확인하세요.")
    return content if isinstance(content, str) else ""


def configure(new):
    """앱에서 받은 설정으로 실제 호출까지 해 보고, 되면 저장. 키를 비우면 같은 주소일 때만 기존 키를 유지"""
    if not all(isinstance(new.get(k, ""), str) for k in ("url", "model", "key")):
        raise AIError("설정 형식이 잘못되었습니다.")
    old = load_config()
    if not new.get("url", "").strip():
        save_config(dict.fromkeys(FIELDS, ""))
        return
    cfg = {"url": normalize_url(new["url"]), "model": new.get("model", "").strip(),
           "key": new.get("key", "").strip(), "profile": "standard"}
    if not cfg["key"] and cfg["url"] == old["url"]:
        cfg["key"] = old["key"]
    if not re.fullmatch(r"[\x21-\x7e]*", cfg["key"]):
        raise AIError("API 키에 쓸 수 없는 문자가 있습니다.")
    models = []
    try:
        host = urllib.parse.urlsplit(cfg["url"]).hostname
        found = call_ai(cfg, "/models" + ("?limit=1000" if host == "api.anthropic.com" else ""), timeout=20, retries=1)
        models = [m for m in found["data"] if isinstance(m["id"], str)]
    except AIError as e:
        if e.code != 404 or not cfg["model"]:   # 모델 목록이 없는 서버는 모델 이름을 직접 적으면 허용
            raise
    except (KeyError, TypeError):
        raise AIError("OpenAI 호환 응답이 아닙니다. 주소를 확인하세요.")
    ids = [re.sub(r"^models/", "", m["id"]) for m in models]
    if any(m.get("owned_by") == "vllm" for m in models):
        cfg["profile"] = "vllm"
    if not cfg["model"]:
        if len(ids) != 1:
            raise AIError("키가 확인되었습니다. 모델 칸에서 모델을 골라 다시 저장하세요. (%d개)" % len(ids), models=ids)
        cfg["model"] = ids[0]
    probe = {"system": "JSON으로만 답한다.", "user": "ok를 true로 답해라.", "schema": {
        "type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}}
    profiles = [cfg["profile"]] + (["legacy"] if cfg["profile"] == "standard" else [])
    for i, cfg["profile"] in enumerate(profiles):
        try:
            content = chat(cfg, probe, timeout=90, retries=1)
            break
        except AIError as e:
            if e.code in (400, 422) and i + 1 < len(profiles):
                first = e
                continue
            if i:       # 두 방식 모두 실패하면 표준 방식의 오류가 더 유용
                e = first
            raise AIError("모델 '%s' 호출 실패: %s" % (cfg["model"], e), models=ids)
    try:
        if not isinstance(json.loads(content)["ok"], bool):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise AIError("이 모델은 JSON 형식 응답(구조화된 출력)을 지원하지 않습니다. 다른 모델을 고르세요.", models=ids)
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
        return {"app": "yt-raffle", "root": ROOT, "build": BUILD, "ai": bool(cfg["url"]),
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
        if self.path not in ("/ai/chat", "/ai/config", "/ai/quit") or not json_type or not 0 < size <= MAX_BODY:
            self.close_connection = True
            return self.reply(400, {"error": "bad request"})
        try:
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.reply(400, {"error": "bad request"})
        try:
            if self.path == "/ai/quit":
                self.close_connection = True
                self.reply(200, {})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return None
            if self.path == "/ai/config":
                configure(body)
                return self.reply(200, self.status())
            cfg = load_config()
            if not cfg["url"]:
                raise AIError("AI 서버가 설정되지 않았습니다.")
            cfg["profile"] = cfg["profile"] or "vllm"
            self.reply(200, {"content": chat(cfg, body)})
        except AIError as e:
            self.reply(502, {"error": str(e), "models": e.models})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"   # Windows에서는 켜 두면 같은 포트에 두 개가 뜰 수 있다

    def server_bind(self):
        # 기본 구현은 PC 이름을 DNS로 조회하는데, Mac에서 수십 초 걸리는 경우가 있어 건너뛴다
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


# 시스템 프록시 설정이 있어도 이 PC로는 직접 접속
local = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def running(port):
    """이 폴더의 앱 서버가 그 포트에 떠 있으면 버전을 돌려준다"""
    try:
        with local.open("http://127.0.0.1:%d/ai/status" % port, timeout=2) as r:
            d = json.load(r)
        if d.get("app") == "yt-raffle" and d.get("root") == ROOT:
            return d.get("build") or "old"
    except Exception:
        pass
    return None


def port_free(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return False
    except OSError:
        return True


def quit_old(port):
    """업데이트 전에 켜진 서버를 끈다. 꺼졌으면 True"""
    try:
        local.open(urllib.request.Request("http://127.0.0.1:%d/ai/quit" % port, data=b"{}",
                                          headers={"Content-Type": "application/json"}), timeout=5).close()
    except Exception:
        return False
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if port_free(port):
            return True
        time.sleep(0.1)
    return False


def ensure():
    """서버를 띄우고 주소를 출력. 포트를 다른 프로그램이 쓰고 있으면 다음 번호를 쓴다"""
    ports = range(PORT, PORT + 10)
    with ThreadPoolExecutor(len(ports)) as pool:   # Windows는 닫힌 포트 확인이 느려서 한꺼번에 확인
        found = dict(zip(ports, pool.map(running, ports)))
        free = dict(zip(ports, pool.map(port_free, ports)))
    port = next((p for p in ports if found[p]), None)
    if port is not None and found[port] != BUILD and quit_old(port):
        free[port], port = True, None
    if port is None:
        port = next((p for p in ports if free[p]), None)
        if port is None:
            print("쓸 수 있는 포트가 없습니다 (%d~%d)." % (ports[0], ports[-1]), file=sys.stderr)
            return 1
        opts = {"creationflags": 0x00000008 | 0x00000200} if os.name == "nt" else {"start_new_session": True}
        with tempfile.TemporaryFile() as log:
            child = subprocess.Popen([sys.executable, os.path.abspath(__file__)], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=log,
                                     env=dict(os.environ, RAFFLE_PORT=str(port)), **opts)
            deadline = time.monotonic() + 20
            while not running(port):
                if child.poll() is not None or time.monotonic() > deadline:
                    log.seek(0)
                    lines = log.read().decode("utf-8", "replace").strip().splitlines()
                    print("로컬 서버를 켜지 못했습니다: " + (lines[-1] if lines else "응답 없음"), file=sys.stderr)
                    return 1
                time.sleep(0.1)
    print("http://127.0.0.1:%d/" % port)
    return 0


def main():
    if "--ensure" in sys.argv:
        return ensure()
    httpd = Server(("127.0.0.1", PORT), Handler)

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
