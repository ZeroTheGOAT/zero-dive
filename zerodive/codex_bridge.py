"""Local OpenAI-compatible bridge to a persistent Codex app-server."""
from __future__ import annotations

import argparse
import json
import os
import queue
import select
import socket
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8792
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def port() -> int:
    try:
        value = int(os.environ.get("ZERODIVE_CODEX_BRIDGE_PORT", DEFAULT_PORT))
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return value if 0 < value < 65536 else DEFAULT_PORT


def _url(p):
    return f"http://{DEFAULT_HOST}:{p}/v1"


def base_url() -> str:
    return _url(port())


def codex_path() -> str | None:
    appdata = os.environ.get("APPDATA", "")
    for value in (os.environ.get("ZERODIVE_CODEX"), "codex", os.path.join(appdata, "npm", "codex.cmd") if appdata else None, os.path.join(appdata, "npm", "codex.exe") if appdata else None, str(Path.home() / ".local/bin/codex"), "/opt/homebrew/bin/codex", "/usr/local/bin/codex"):
        if value:
            path = Path(value).expanduser()
            if path.is_file():
                return str(path)
            found = shutil.which(str(value))
            if found:
                return found
    return None


def _argv(path, *args):
    if sys.platform == "win32" and path.lower().endswith((".cmd", ".bat")):
        return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", subprocess.list2cmdline([path, *args])]
    return [path, *args]


def login_status(timeout: float = 8.0) -> tuple[bool, str]:
    path = codex_path()
    if not path:
        return False, "Codex CLI was not found."
    try:
        result = subprocess.run(_argv(path, "login", "status"), capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW)
        output = (result.stdout + result.stderr).lower()
        if result.returncode == 0 and "chatgpt" in output and ("logged in" in output or "signed in" in output):
            return True, "Signed in with ChatGPT."
        return False, "Not signed in with ChatGPT. Run codex login."
    except (OSError, subprocess.SubprocessError):
        return False, "Could not check Codex login. Run codex login."


def _get(url, timeout=0.6):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


def health(port: int | None = None, timeout: float = 0.6) -> dict | None:
    try:
        data = _get(f"http://{DEFAULT_HOST}:{port if port is not None else globals()['port']()}/health", timeout)
        return data if isinstance(data, dict) and data.get("ok") and data.get("service") == "codex-bridge" else None
    except (OSError, ValueError):
        return None


class BridgeError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class Session:
    """One RPC reader dispatches replies and per-thread notifications concurrently."""
    def __init__(self):
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.pending = {}
        self.threads = {}
        self.next_id = 0
        self.process = None
        self.models = []
        self.start_lock = threading.Lock()

    def alive(self):
        return self.process is not None and self.process.poll() is None

    def ensure(self):
        with self.start_lock:
            if self.alive() and self.models:
                return
            self.close()
            path = codex_path()
            if not path:
                raise BridgeError("Codex CLI was not found.", 503)
            try:
                self.process = subprocess.Popen(_argv(path, "app-server"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=_NO_WINDOW, bufsize=1)
            except OSError as exc:
                raise BridgeError(f"Could not start Codex: {exc}", 503) from exc
            proc = self.process
            threading.Thread(target=self._read, args=(proc,), daemon=True).start()
            try:
                self.rpc("initialize", {"clientInfo": {"name": "zerodive", "version": "1"}, "capabilities": {"experimentalApi": True}})
                result = self.rpc("model/list", {})
                models = []
                for item in result.get("data", []):
                    levels = [v.get("reasoningEffort") for v in item.get("supportedReasoningEfforts", []) if v.get("reasoningEffort")] or ["low", "medium", "high"]
                    models.append({"id": item.get("model") or item.get("id"), "object": "model", "created": 0, "owned_by": "openai", "title": item.get("displayName") or item.get("model") or item.get("id"), "levels": levels, "vision": "image" in item.get("inputModalities", [])})
                self.models = [m for m in models if m["id"]]
                if not self.models:
                    raise BridgeError("Codex returned no models.", 503)
            except Exception:
                self.close()
                raise

    def _read(self, proc):
        try:
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                with self.lock:
                    if "id" in msg and ("result" in msg or "error" in msg):
                        target = self.pending.get(msg["id"])
                    else:
                        params = msg.get("params") or {}
                        target = self.threads.get(params.get("threadId"))
                    if target:
                        target.put(msg)
        finally:
            with self.lock:
                if self.process is proc:
                    for target in list(self.pending.values()) + list(self.threads.values()):
                        target.put({"_closed": True})

    def rpc(self, method, params, timeout=30):
        target = queue.Queue()
        with self.lock:
            self.next_id += 1
            ident = self.next_id
            self.pending[ident] = target
        try:
            with self.write_lock:
                if not self.alive():
                    raise BridgeError("Codex app-server is not running.")
                self.process.stdin.write(json.dumps({"id": ident, "method": method, "params": params}, ensure_ascii=False) + "\n")
                self.process.stdin.flush()
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise BridgeError(f"Codex {method} timed out.")
                try:
                    response = target.get(timeout=min(left, 0.25))
                    break
                except queue.Empty:
                    if not self.alive():
                        raise BridgeError("Codex app-server exited.") from None
            if response.get("_closed"):
                raise BridgeError("Codex app-server exited.")
            if "error" in response:
                raise BridgeError(str(response["error"].get("message", "Codex request failed.")))
            return response.get("result") or {}
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise BridgeError("Codex app-server disconnected.") from exc
        finally:
            with self.lock:
                self.pending.pop(ident, None)

    def close(self):
        proc, self.process = self.process, None
        self.models = []
        # Wake everyone waiting on this app-server at once instead of letting each RPC run into its timeout.
        with self.lock:
            for target in list(self.pending.values()) + list(self.threads.values()):
                target.put({"_closed": True})
            self.pending.clear()
            self.threads.clear()
        if proc and proc.poll() is None:
            try:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW, check=False, timeout=8)
                else:
                    proc.terminate()
            except Exception:  # noqa: BLE001 - closing must still try the direct kill below
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            try:
                proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:  # noqa: BLE001
                    pass
        if proc:
            for stream in (proc.stdin, proc.stdout):
                if stream:
                    try:
                        stream.close()
                    except OSError:
                        pass


def translate(messages):
    if not isinstance(messages, list):
        raise BridgeError("messages must be a list.", 400)
    instructions, inputs = [], []
    for message in messages:
        if not isinstance(message, dict):
            raise BridgeError("Each message must be an object.", 400)
        role, content = message.get("role"), message.get("content")
        if role not in ("system", "developer", "user", "assistant"):
            raise BridgeError(f"Unsupported message role: {role}.", 400)
        parts = [{"type": "text", "text": content}] if isinstance(content, str) else content
        if not isinstance(parts, list):
            raise BridgeError("Message content must be text or a list of parts.", 400)
        for part in parts:
            if not isinstance(part, dict):
                raise BridgeError("Invalid content part.", 400)
            if part.get("type") == "text" and isinstance(part.get("text"), str):
                text = part["text"]
                if role in ("system", "developer"):
                    instructions.append(text)
                else:
                    inputs.append({"type": "text", "text": ("Assistant: " if role == "assistant" else "") + text})
            elif part.get("type") == "image_url" and role == "user":
                image = part.get("image_url")
                url = image.get("url") if isinstance(image, dict) else None
                if not isinstance(url, str) or not url.startswith("data:image/") or ";base64," not in url:
                    raise BridgeError("Images must use a base64 data:image URL; remote URLs are unsupported.", 400)
                inputs.append({"type": "image", "url": url})
            else:
                raise BridgeError("Unsupported message content part.", 400)
    if not inputs:
        raise BridgeError("At least one user or assistant content item is required.", 400)
    return "\n\n".join(instructions), inputs


def usage_map(token_usage):
    last = token_usage.get("last", {})
    inp, out = last.get("inputTokens", 0), last.get("outputTokens", 0)
    return {"prompt_tokens": inp, "completion_tokens": out, "total_tokens": inp + out, "prompt_tokens_details": {"cached_tokens": last.get("cachedInputTokens", 0)}}


def chunk(ident, created, model, delta, finish=None):
    return {"id": ident, "object": "chat.completion.chunk", "created": created, "model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def _error(message, status=502):
    return {"error": {"message": str(message), "type": "invalid_request_error" if status == 400 else "bridge_error"}}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address):
        super().__init__(address, Handler)
        self.session = Session()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send_json(self, status, value):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        session = self.server.session
        if path == "/health":
            self.send_json(200, {"ok": True, "service": "codex-bridge", "base_url": _url(self.server.server_port), "codex": codex_path() or "", "app_server": session.alive() and bool(session.models), "models": [m["id"] for m in session.models]})
        elif path in ("/v1/models", "/models"):
            try:
                session.ensure()
                self.send_json(200, {"object": "list", "data": session.models})
            except Exception as exc:
                self.send_json(503, _error(exc, 503))
        else:
            self.send_json(404, _error("Not found", 404))

    def do_POST(self):
        if self.path.split("?", 1)[0] not in ("/v1/chat/completions", "/chat/completions"):
            self.send_json(404, _error("Not found", 404))
            return
        session = self.server.session
        streaming = False
        thread_id = turn_id = None
        events = queue.Queue()
        finished = False
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 25_000_000:
                raise BridgeError("Invalid request length.", 400)
            try:
                payload = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError) as exc:
                raise BridgeError("Invalid JSON.", 400) from exc
            if not isinstance(payload, dict):
                raise BridgeError("Request must be a JSON object.", 400)
            instructions, inputs = translate(payload.get("messages"))
            session.ensure()
            ids = [m["id"] for m in session.models]
            model = payload.get("model") or ids[0]
            if model not in ids:
                raise BridgeError("Unknown model. Available: " + ", ".join(ids), 400)
            info = next(m for m in session.models if m["id"] == model)
            effort = payload.get("reasoning_effort", payload.get("effort")) or "low"
            if effort == "none":
                effort = "low"
            if effort not in info["levels"]:
                raise BridgeError("Invalid effort. Available: " + ", ".join(info["levels"]), 400)
            result = session.rpc("thread/start", {"cwd": tempfile.gettempdir(), "ephemeral": True, "isolatedDynamicTools": True, "environments": [], "selectedCapabilityRoots": [], "baseInstructions": "Answer directly.", "developerInstructions": instructions, "sandbox": "read-only", "approvalPolicy": "never", "model": model})
            thread_id = result["thread"]["id"]
            with session.lock:
                session.threads[thread_id] = events
            result = session.rpc("turn/start", {"threadId": thread_id, "effort": effort, "input": inputs})
            turn_id = result["turn"]["id"]
            ident, created = "chatcmpl-" + uuid.uuid4().hex, int(time.time())
            streaming = payload.get("stream") is True
            if streaming:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
            text_parts, usage = [], None
            deadline = time.monotonic() + 180
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise BridgeError("Codex turn timed out.")
                try:
                    event = events.get(timeout=min(remaining, 0.5))
                except queue.Empty:
                    try:
                        readable, _, _ = select.select([self.connection], [], [], 0)
                        if readable and not self.connection.recv(1, socket.MSG_PEEK):
                            raise ConnectionResetError("Client disconnected")
                    except (ConnectionResetError, ConnectionAbortedError):
                        raise
                    except OSError:
                        raise ConnectionResetError("Client disconnected")
                    continue
                if event.get("_closed"):
                    raise BridgeError("Codex app-server exited.")
                method, params = event.get("method"), event.get("params") or {}
                event_turn = params.get("turnId")
                if event_turn and event_turn != turn_id:
                    continue
                if method == "item/agentMessage/delta":
                    delta = params.get("delta", "")
                    text_parts.append(delta)
                    if streaming:
                        self.sse(chunk(ident, created, model, {"content": delta}))
                elif method == "thread/tokenUsage/updated":
                    usage = usage_map(params.get("tokenUsage") or {})
                elif method == "error":
                    if params.get("willRetry"):
                        continue                     # Codex is reconnecting by itself ("Reconnecting... 1/5"); the turn goes on
                    raise BridgeError((params.get("error") or {}).get("message", "Codex turn failed."))
                elif method == "turn/completed":
                    turn = params.get("turn") or {}
                    status = turn.get("status")
                    if status != "completed":
                        error = turn.get("error") or {}
                        raise BridgeError(error.get("message") or f"Codex turn {status}.")
                    finished = True
                    break
            if streaming:
                self.sse(chunk(ident, created, model, {}, "stop"))
                if usage is not None:
                    self.sse({"id": ident, "object": "chat.completion.chunk", "created": created, "model": model, "choices": [], "usage": usage})
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            else:
                answer = {"id": ident, "object": "chat.completion", "created": created, "model": model, "choices": [{"index": 0, "message": {"role": "assistant", "content": "".join(text_parts)}, "finish_reason": "stop"}]}
                if usage is not None:
                    answer["usage"] = usage
                self.send_json(200, answer)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as exc:
            status = exc.status if isinstance(exc, BridgeError) else 502
            try:
                if streaming:
                    self.sse(_error(exc, status))
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                else:
                    self.send_json(status, _error(exc, status))
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
        finally:
            if thread_id:
                with session.lock:
                    session.threads.pop(thread_id, None)
                if turn_id and not finished and session.alive():
                    try:
                        session.rpc("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, timeout=3)
                    except BridgeError:
                        pass

    def sse(self, value):
        self.wfile.write(("data: " + json.dumps(value, ensure_ascii=False) + "\n\n").encode("utf-8"))
        self.wfile.flush()


_servers = {}
_servers_lock = threading.Lock()


def start(port: int | None = None, wait: float = 8.0) -> bool:
    p = port if port is not None else globals()["port"]()
    with _servers_lock:
        if health(p):
            return True
        if p in _servers:
            return False
        try:
            server = Server((DEFAULT_HOST, p))
        except OSError:
            return False
        _servers[p] = server
        threading.Thread(target=server.serve_forever, daemon=True).start()
    deadline = time.monotonic() + max(wait, 0)
    while time.monotonic() < deadline:
        if health(p):
            return True
        time.sleep(0.02)
    if health(p):
        return True
    # The server bound the port but never answered: drop it so a later attempt is not stuck behind a dead entry.
    with _servers_lock:
        if _servers.get(p) is server:
            _servers.pop(p, None)
    threading.Thread(target=server.shutdown, daemon=True).start()
    try:
        server.server_close()
    except OSError:
        pass
    server.session.close()
    return False


def stop(port: int | None = None) -> None:
    p = port if port is not None else globals()["port"]()
    with _servers_lock:
        server = _servers.pop(p, None)
    if server:
        server.shutdown()
        server.server_close()
        server.session.close()


def quick_bridge(port: int | None = None) -> dict:
    p = port if port is not None else globals()["port"]()
    url = _url(p)
    def result(ok, code, message, **extra):
        return {"ok": ok, "code": code, "message": message, "base_url": url, **extra}
    try:
        if not health(p):
            if not codex_path():
                return result(False, "no-codex", "Codex CLI was not found. Install it with: npm install -g @openai/codex")
            signed_in, _ = login_status()
            if not signed_in:
                return result(False, "not-logged-in", "Sign in with ChatGPT by running: codex login")
            if not start(p):
                return result(False, "bridge-down", f"Could not start Codex bridge on port {p}; the port may be in use.")
        data = _get(url + "/models", timeout=35)
        models = [m["id"] for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
        return result(True, "ready", "Codex bridge is running.", models=models)
    except Exception as exc:  # noqa: BLE001 - Quick bridge reports every failure as a readable result
        return result(False, "error", f"Could not load Codex models: {exc}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=port())
    args = parser.parse_args()
    if not start(args.port):
        raise SystemExit(f"Could not bind Codex bridge on port {args.port}.")
    print(_url(args.port), flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        stop(args.port)


if __name__ == "__main__":
    main()
