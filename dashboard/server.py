"""The local web server: static files from web/, the JSON answers of the app, and a stream of events. Only for this PC."""
import hashlib
import json
import logging
import queue
import re
import select
import socket
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from model import RANGES

NAME = "AnnoDashboard"
QUESTION, ANSWER = "X-Dashboard-Question", "X-Dashboard-Answer"      # a second start recognises the first one by it, see proof()
JSON = "application/json; charset=utf-8"
PING_S = 15
LOADS_S = 20                        # a page that was asked for may take so long to open its stream
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".otf": "font/otf", ".ttf": "font/ttf",
         ".woff2": "font/woff2"}

# not in a frame, not as part of another page, and no hold on its window
APART = (("X-Frame-Options", "DENY"), ("Cross-Origin-Resource-Policy", "same-origin"), ("Cross-Origin-Opener-Policy", "same-origin"))

log = logging.getLogger(__name__)


class Events:
    """Hands every event to every open page."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pages, self._left = set(), None               # since when there is no page; may be in the future, see expect()

    def open(self):
        page = queue.SimpleQueue()
        with self._lock:
            self._pages.add(page)
            self._left = None
        return page

    def close(self, page):
        with self._lock:
            self._pages.discard(page)
            self._left = max(self._left or 0, time.monotonic())

    def expect(self, seconds):
        """A page is on its way: it does not count as missing before that time is over."""
        with self._lock:
            self._left = max(self._left or 0, time.monotonic() + seconds)

    def connected(self):
        with self._lock:
            return bool(self._pages)

    def left(self):
        """For how many seconds a page has been missing. 0 if there is one or if none was ever asked for."""
        with self._lock:
            return 0 if self._pages or self._left is None else max(0, time.monotonic() - self._left)

    def send(self, event):
        """event: a dict, or None to end all streams."""
        with self._lock:
            for page in self._pages:
                page.put(event)


class Server(ThreadingHTTPServer):
    """Set .app before serving; it needs state(island or "auto") -> dict, good(island, good, span) -> dict or None, update(), events."""
    daemon_threads = True
    allow_reuse_address = False     # on Windows it would allow two servers on one port

    def __init__(self, port, web, own=None, key=b""):
        """web: the page. own: folder that has icons and fonts, taken from the game. key: known only to this user of the PC."""
        self.app, self.web, self.own, self.key = None, web.resolve(), Path(own or web).resolve(), key
        super().__init__(("127.0.0.1", port), Handler)
        self.hosts = {f"127.0.0.1:{self.server_port}", f"localhost:{self.server_port}"}

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)    # without the name lookup of HTTPServer
        self.server_name, self.server_port = self.server_address

    def handle_error(self, request, client_address):
        log.debug("connection ended", exc_info=True)


def proof(key, question):
    """Only who knows the key can answer. Another program that has taken the port, maybe one of another user, cannot."""
    return hashlib.sha256(key + question.encode()).hexdigest()


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = NAME, ""
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *args):
        pass

    def _foreign(self, api):
        """Does another web page ask? Its browser says so. A foreign name in Host: it made its own address point to this PC."""
        host = self.headers.get("Host", "").lower()
        return (host not in self.server.hosts or self.headers.get("Origin", f"http://{host}") != f"http://{host}"
                or api and self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none"))

    def do_GET(self):
        url = urlsplit(self.path)
        if self._foreign(url.path.startswith("/api/")):
            return self._json({"error": "host"}, 403)
        if url.path == "/":                                 # also a second start, before it opens the page
            self.server.app.events.expect(LOADS_S)
        if not url.path.startswith("/api/"):
            return self._file(unquote(url.path))
        query, app = {k: v[-1] for k, v in parse_qs(url.query).items()}, self.server.app
        try:
            if url.path == "/api/events":
                return self._events()
            if url.path == "/api/state":
                island = query.get("island", "auto")
                call = app.state, (island if island == "auto" else int(island),)
            elif url.path == "/api/good":
                call = app.good, (int(query["island"]), int(query["good"]), query.get("range", "1h"))
                RANGES[call[1][2]]                          # KeyError if there is no such range
            else:
                return self._json({"error": "unknown"}, 404)
        except (KeyError, ValueError):
            return self._json({"error": "request"}, 400)
        try:
            answer = call[0](*call[1])
            body = self._text(answer or {"error": "unknown"})
        except Exception:
            log.exception("no answer to %s", self.path)
            return self._json({"error": "internal"}, 500)
        self._send(body, JSON, 200 if answer else 404)

    def do_POST(self):
        self.close_connection = True                # a body, if there is one, is not read
        if self.path != "/api/update":
            return self._refuse()
        if self._foreign(True) or not self.headers.get("Origin"):
            return self._json({"error": "host"}, 403)
        self.server.app.update()
        self._json({"ok": True})

    def _refuse(self):
        self.close_connection = True                # a body, if there is one, is not read
        self._json({"error": "method"}, 405)

    do_HEAD = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _refuse

    def _send(self, body, kind, status=200, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if question := self.headers.get(QUESTION):
            self.send_header(ANSWER, proof(self.server.key, question))
        if status == 405:
            self.send_header("Allow", "GET")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def end_headers(self):
        for name, value in APART:
            self.send_header(name, value)
        super().end_headers()

    @staticmethod
    def _text(data):
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()

    def _json(self, data, status=200):
        self._send(self._text(data), JSON, status)

    def _file(self, path):
        path = {"/": "/index.html", "/favicon.ico": "/app.ico"}.get(path, path)
        if re.fullmatch(r"(/[\w-][\w. -]*)+", path):        # plain names only: no "..", drive, backslash or stream
            base = root = self.server.web
            if (first := path.split("/")[1]) in ("icons", "fonts"):         # nothing else of the own files
                base, root = self.server.own, self.server.own / first
            file = (base / path[1:]).resolve()
            kind = TYPES.get(file.suffix.lower())
            if kind and file.is_relative_to(root) and file.is_file():
                return self._send(file.read_bytes(), kind, cache="max-age=3600" if path.startswith("/icons/") else "no-cache")
        self._json({"error": "not found"}, 404)

    def _events(self):
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        page = self.server.app.events.open()
        try:
            self.wfile.write(b"retry: 2000\n\n")
            ping = time.monotonic() + PING_S
            while True:
                try:
                    event = page.get(timeout=min(1, PING_S))
                except queue.Empty:
                    if select.select([self.connection], [], [], 0)[0] and not self.connection.recv(1, socket.MSG_PEEK):
                        return                      # the page was closed; writing would notice it much later
                    if time.monotonic() >= ping:
                        self.wfile.write(b": still here\n\n")
                        ping = time.monotonic() + PING_S
                    continue
                if event is None:
                    return
                self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
        except OSError:
            pass                                    # the page was closed
        finally:
            self.server.app.events.close(page)
