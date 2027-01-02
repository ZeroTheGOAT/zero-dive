"""ChatGPT subscription access through the local Codex app server over stdio."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
import weakref
from contextlib import closing, suppress
from pathlib import Path

from .models import LEVELS, IncompleteReply, Model, ModelError, Offer, Timing


def _executable() -> str:
    path = shutil.which("codex")
    if not path and os.name == "nt":
        # A shortcut can inherit a PATH older than the Codex desktop installation.
        path = shutil.which(str(Path.home() / "AppData/Local/Programs/OpenAI/Codex/bin/codex.exe"))
    if not path:
        raise ModelError("Install the Codex CLI, then run codex login and choose Sign in with ChatGPT.")
    return path


def _read(stdout, inbox):
    try:
        with stdout:
            for line in stdout:
                inbox.put(line)
    finally:
        inbox.put(None)


def _stop(process, kept=(), inbox=None):
    """`kept`: the stored threads that hold the instructions. Codex takes them off the disk again, and ends only when that is done."""
    with suppress(OSError, ValueError, queue.Empty):
        left = {f"delete {n}": thread for n, thread in enumerate(kept)}
        for n, thread in left.items():
            process.stdin.write((json.dumps({"id": n, "method": "thread/delete", "params": {"threadId": thread}}) + "\n").encode())
        process.stdin.flush()
        end = time.monotonic() + 1.5
        while left and inbox and (line := inbox.get(timeout=max(end - time.monotonic(), 0.001))) is not None:
            left.pop(json.loads(line).get("id"), None)
    with suppress(OSError):
        process.stdin.close()
    try:
        process.wait(timeout=0.2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class _Server:
    """One request at a time. A reader thread lets Esc interrupt even a silent turn."""
    def __init__(self):
        args = [_executable(), "app-server", "--stdio", "-c", 'model_provider="openai"',
                "-c", 'web_search="disabled"', "-c", "mcp_servers={}", "-c", "project_doc_max_bytes=0",
                "--disable", "apps", "--disable", "plugins", "--disable", "hooks", "--disable", "shell_tool"]
        env = os.environ.copy()
        for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
            env.pop(name, None)
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         cwd=Path.home(), env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            raise ModelError("Could not start Codex. Check the Codex CLI installation.") from e
        self.kept = []                   # see base()
        self.inbox = queue.Queue()
        self.close = weakref.finalize(self, _stop, self.proc, self.kept, self.inbox)
        self.number = 0
        self.early = {}                  # answers that came before somebody waited for them
        self.ready = None                # the next thread, asked for ahead: its options and the number of that request
        self.bases = {}                  # instructions -> the stored thread that holds them, or None when this Codex cannot do that
        self.patience = 30               # seconds for an answer
        threading.Thread(target=_read, args=(self.proc.stdout, self.inbox), daemon=True).start()

    def send(self, **message):
        try:
            self.proc.stdin.write((json.dumps(message) + "\n").encode())
            self.proc.stdin.flush()
        except (OSError, ValueError) as e:
            raise ModelError("Codex disconnected. Check that codex app-server can start.") from e

    def receive(self, tick, deadline):
        while True:
            tick()
            if time.monotonic() >= deadline:
                raise ModelError("Codex took too long to respond.")
            try:
                line = self.inbox.get(timeout=0.1)
            except queue.Empty:
                continue
            if line is None:
                raise ModelError("Codex disconnected. Check that codex app-server can start.")
            try:
                msg = json.loads(line)
            except ValueError as e:
                raise ModelError("Codex sent an unreadable reply.") from e
            if "method" in msg and "id" in msg:
                # ZeroDive alone handles desktop actions and permissions.
                self.send(id=msg["id"], error={"code": -32601, "message": "Tools are unavailable"})
                raise ModelError("Codex requested a tool instead of answering ZeroDive.")
            return msg

    def ask(self, method, params) -> int:
        """Send it, and do not wait. answer() gives what came of it."""
        self.number += 1
        self.send(id=self.number, method=method, params=params)
        return self.number

    def answer(self, number, tick):
        deadline = time.monotonic() + self.patience
        while number not in self.early:
            msg = self.receive(tick, deadline)
            if "id" in msg:              # all else is about a reply that nobody reads any more
                self.early[msg["id"]] = msg
        msg = self.early.pop(number)
        if error := msg.get("error"):
            raise ModelError(f"Codex: {error['message'][:300]}")
        return msg["result"]

    def call(self, method, params, tick):
        return self.answer(self.ask(method, params), tick)

    def base(self, options, tick) -> str | None:
        """A stored thread with the instructions and nothing else. Every request goes to a copy of it: OpenAI then knows the instructions again and
        counts them far less, which it does not do for a new thread. The copies, with the screens in them, are never stored."""
        key = json.dumps(options, sort_keys=True)
        if key not in self.bases:
            self.bases[key] = None
            try:
                thread = self.call("thread/start", {**options, "ephemeral": False}, tick)["thread"]["id"]
                self.kept.append(thread)
                self.call("thread/inject_items", {"threadId": thread, "items": [
                    {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "The request follows."}]}]}, tick)
                self.bases[key] = thread
            except ModelError:           # an older Codex
                if self.proc.poll() is not None:
                    raise
        return self.bases[key]

    def _new(self, options) -> int:
        """Ask for a thread for one request, and do not wait."""
        if base := self.bases.get(json.dumps(options, sort_keys=True)):
            return self.ask("thread/fork", {"threadId": base, "ephemeral": True, "excludeTurns": True, "sandbox": options["sandbox"], "approvalPolicy": options["approvalPolicy"]})
        return self.ask("thread/start", options)

    def thread(self, options, tick) -> str:
        """A new thread for one request. The one that was prepared after the last request, when it is of the same kind."""
        ready, self.ready = self.ready, None
        prepared = self.early.pop(ready[1], None) if ready else None
        self.early.clear()
        if prepared:
            self.early[ready[1]] = prepared
        if ready and ready[0] == options:
            return self.answer(ready[1], tick)["thread"]["id"]
        if prepared and "result" in prepared:
            self.ask("thread/unsubscribe", {"threadId": prepared["result"]["thread"]["id"]})
        self.base(options, tick)
        return self.answer(self._new(options), tick)["thread"]["id"]

    def over(self, thread, turn, options) -> bool:
        """This request is done with. `turn`: it is still being answered, and nobody wants the rest. Nothing here waits. False when the server is gone."""
        try:
            if turn:
                self.ask("turn/interrupt", {"threadId": thread, "turnId": turn})
            self.ask("thread/unsubscribe", {"threadId": thread})
            self.ready = options, self._new(options)
        except ModelError:
            return False
        return True

    def connect(self, tick):
        if not self.number:
            self.call("initialize", {"clientInfo": {"name": "zerodive", "version": "1.0"},
                                     "capabilities": {"experimentalApi": True}}, tick)
            self.send(method="initialized")
        account = self.call("account/read", {"refreshToken": False}, tick).get("account")
        if not account or account.get("type") != "chatgpt":
            raise ModelError("Run codex login in a terminal and sign in with ChatGPT to use your subscription.", 401)


def offers() -> list[Offer]:
    found = []
    with closing(_Server()) as server:
        tick = lambda: None
        server.connect(tick)
        cursor = None
        while True:
            page = server.call("model/list", {"cursor": cursor, "includeHidden": False}, tick)
            for row in page["data"]:
                name = row.get("model") or row["id"]
                levels = [item["reasoningEffort"] for item in row.get("supportedReasoningEfforts", [])]
                offer = Offer(name, row.get("displayName") or name, vision="image" in row.get("inputModalities", []),
                              levels=[x for x in LEVELS if x in levels])
                found.insert(0 if row.get("isDefault") else len(found), offer)
            cursor = page.get("nextCursor")
            if not cursor:
                break
    if not found:
        raise ModelError("Codex listed no models for this ChatGPT account.")
    return found


def _input(text, image, earlier):
    items = [{"type": "text", "text": text}]
    if image:
        for label, picture in [*earlier, ("The screen now:" if earlier else "", image)]:
            if label:
                items.append({"type": "text", "text": label})
            items.append({"type": "image", "url": "data:image/jpeg;base64," + picture})
    return items


class Client:
    """Keep one server warm. Concurrent calibration and background requests use separate servers."""
    def __init__(self):
        self.idle = None
        self.closed = False
        self.lock = threading.Lock()
        self.warming = None

    def close(self):
        with self.lock:
            self.closed = True
            if self.idle:
                self.idle.close()
                self.idle = None

    def warm(self) -> None:
        """Start the server before the first request, and do not wait for it. That alone takes more than a second."""
        self.warming = threading.Thread(target=self._warm, daemon=True, name="ZeroDive Codex")
        self.warming.start()

    def _warm(self) -> None:
        server = None
        try:
            server = _Server()
            server.connect(lambda: None)
        except ModelError:               # the first request will say what is wrong
            if server:
                server.close()
            return
        self._keep(server)

    def _keep(self, server) -> None:
        with self.lock:
            if not self.closed and not self.idle:
                self.idle = server
                return
        server.close()

    def stream(self, model: Model, system, text, image, earlier, effort, max_tokens):
        model.tick()
        model.timing = timing = Timing()
        started = time.monotonic()
        while (warming := self.warming) and warming.is_alive():
            model.tick()
            warming.join(0.02)
        with self.lock:
            if self.closed:
                raise ModelError("The Codex connection is closed.")
            server, self.idle = self.idle, None
        # Each prompt already contains ZeroDive's context. Never carry over a previous task.
        options = {"ephemeral": True, "modelProvider": "openai", "sandbox": "read-only",
                   "approvalPolicy": "never", "environments": [],
                   "baseInstructions": f"Return only the requested text. Do not use tools. Limit your reply to {max_tokens} tokens.\n{system}"}
        if model.name != "default":
            options["model"] = model.name
        thread = None
        if server:                       # the one of the last request. If it does not answer soon, a new one does
            try:
                if server.proc.poll() is None:
                    server.patience = 3
                    server.connect(model.tick)
                    thread = server.thread(options, model.tick)
                    server.patience = 30
            except ModelError as e:
                if e.status == 401:
                    raise
            finally:
                if not thread:
                    server.close()
        if not thread:
            server = _Server()
        works = False                    # it can take the next request
        try:
            if not thread:
                server.connect(model.tick)
                thread = server.thread(options, model.tick)
            params = {"threadId": thread, "input": _input(text, image, earlier), "environments": []}
            if effort:
                params["effort"] = effort
            turn = server.call("turn/start", params, model.tick)["turn"]["id"]
            try:
                yield from _reply(server, model, thread, turn, timing, started)
            except ModelError:
                raise
            except BaseException:        # most replies are given up after their first steps, and a new server would cost the next one more than a second
                works = server.over(thread, turn, options)
                raise
            works = server.over(thread, None, options)
        finally:
            timing.total = (time.monotonic() - started) * 1000
            model.thinking = False
            if works:
                self._keep(server)
            else:
                server.close()


def _reply(server, model, thread, turn, timing, started):
    message = None
    while True:
        event = server.receive(model.tick, started + 180)
        method, data = event.get("method"), event.get("params", {})
        if data.get("threadId") != thread or data.get("turnId", turn) != turn:
            continue
        if method == "item/started":
            item = data["item"]
            if item["type"] == "reasoning":
                model.thinking = True
            if item["type"] == "agentMessage" and item.get("phase") != "commentary":
                message = item["id"]
        elif method == "item/agentMessage/delta" and message and data["itemId"] == message:
            model.thinking = False
            if not timing.first:
                timing.first = (time.monotonic() - started) * 1000
            yield data["delta"]
        elif method == "thread/tokenUsage/updated":
            usage = data["tokenUsage"]["last"]
            timing.tokens_in, timing.tokens_out = usage["inputTokens"], usage["outputTokens"]
            timing.tokens_cached = usage.get("cachedInputTokens", 0)
        elif method == "turn/completed" and data["turn"]["id"] == turn:
            result = data["turn"]
            if result["status"] != "completed":
                error = result.get("error") or {}
                problem = IncompleteReply if timing.first else ModelError
                raise problem("Codex: " + (error.get("message") or result["status"])[:300])
            return
