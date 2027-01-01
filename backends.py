"""Local terminal transports. No arbitrary socket path or target from MCP."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import psutil


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def clean(text):
    text = re.sub(
        r"(?i)\b(password|token|secret|api[_-]?key|authorization|bearer)([=: \t]+)(?:bearer +)?\S+",
        r"\1\2[redacted]",
        text,
    )
    return re.sub(r"(?:gh[pousr]_|github_pat_|sk-)[\w-]{12,}", "[redacted]", text)


def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=True).encode()).hexdigest()


def prompt(seen):
    return bool(
        re.fullmatch(
            r"(?:PS [^>]{1,512}>|[A-Za-z]:\\[^>]*>|[^$#%\n]{0,256}[$#%])", seen
        )
    )


def process_id(pid):
    p = psutil.Process(int(pid))
    require(p.username() == psutil.Process().username(), "Different user")
    return f"{pid}-{int(p.create_time() * 1_000_000)}"


def tmux_server():
    import libtmux

    socket = os.getenv("UTM_SOCKET")
    return libtmux.Server(socket_path=socket, timeout=4)


def pane_info(p):
    fmt = "#{pid}:#{session_id}:#{window_id}:#{pane_id}:#{pane_pid}:#{pane_in_mode}:#{alternate_on}:#{cursor_x}:#{cursor_y}:#{pane_current_command}:#{pane_tty}:#{pane_dead}:#{synchronize-panes}"
    fields = p.cmd("display-message", "-p", fmt).stdout[0].split(":")
    require(len(fields) == 13, "Cannot identify pane")
    (
        server,
        session,
        window,
        pane,
        pid,
        mode,
        alternate,
        x,
        y,
        client,
        tty,
        dead,
        sync,
    ) = fields
    ref = "tmux:" + process_id(server) + ":" + pane + ":" + process_id(pid)
    return (
        ref,
        dict(session=session, window=window, pane=pane, client=client, tty=tty),
        fields,
    )


class Tmux:
    def list(self):
        rows = {}
        for p in tmux_server().panes:
            try:
                ref, meta, _ = pane_info(p)
                rows[ref] = meta
            except (psutil.Error, ValueError, IndexError):
                continue
        return rows

    def find(self, target):
        pane = target.split(":")[2]
        p = next((x for x in tmux_server().panes if x.pane_id == pane), None)
        require(p and pane_info(p)[0] == target, "Pane unavailable")
        return p

    def snapshot(self, target):
        p = self.find(target)
        ref, meta, fields = pane_info(p)
        _, _, _, _, pid, mode, alternate, x, y, client, tty, dead, sync = fields
        lines = p.cmd("capture-pane", "-p", "-S", "-300").stdout
        body = "\n".join(lines)[-60000:]
        cursor = p.cmd("capture-pane", "-p", "-S", y, "-E", y).stdout
        line = cursor[0] if cursor else ""
        shell = psutil.Process(int(pid))
        foreground = (
            client in ("bash", "zsh", "sh", "pwsh", "fish")
            and shell.name().lstrip("-") == client
        )
        ready = (
            mode == alternate == dead == "0"
            and sync in ("0", "off")
            and foreground
            and not shell.children()
            and prompt(line)
            and int(x) in (len(line), len(line) + 1)
        )
        require(ref == target and pane_info(p)[2] == fields, "Pane changed during read")
        return body, digest(ref, fields, body), ready

    def send(self, target, revision, command):
        p = self.find(target)
        _, current, idle = self.snapshot(target)
        require(current == revision and idle, "Stale or busy pane")
        # One tmux invocation targets a stable pane ID, without resetting the terminal.
        r = p.cmd("send-keys", "-l", "--", command + "\r")
        require(not r.stderr, "Submission uncertain")


class Windows:
    def list(self):
        import console_api as win

        return {
            "win:" + s["session"]: dict(client=s["client"], terminal=s["terminal_pid"])
            for s in win.sessions()
        }

    def snapshot(self, target):
        import console_api as win

        s = win.request(target[4:])
        return s["screen"], s["revision"], s["prompt_candidate"]

    def send(self, target, revision, command):
        import console_api as win

        win.request(target[4:], "submit", revision=revision, command=command)


class Apple:
    """macOS direct Terminal.app and iTerm2 integration, explicit opt-in."""

    def __init__(self, name):
        self.name = name

    def invoke(self, op, target="", command="", expected=""):
        args = dict(app=self.name, op=op, id=target, command=command, expected=expected)
        p = subprocess.run(
            [
                "/usr/bin/osascript",
                "-l",
                "JavaScript",
                str(Path(__file__).with_name("mac.js")),
            ],
            input=json.dumps(args),
            capture_output=True,
            text=True,
            timeout=10,
        )
        require(p.returncode == 0, "Check macOS Automation permissions and session")
        return json.loads(p.stdout)

    def list(self):
        return {
            self.name + ":" + v["id"]: dict(
                window=v["window"], tab=v["tab"], tty=v["tty"]
            )
            for v in self.invoke("list")
        }

    def snapshot(self, target):
        v = self.invoke("read", target.split(":", 1)[1])
        body = v["body"]
        line = body.rstrip("\r\n").splitlines()[-1:] or [""]
        return (
            body,
            digest(target, body, v["busy"]),
            not v["busy"] and prompt(line[0].rstrip()),
        )

    def send(self, target, revision, command):
        body, rev, idle = self.snapshot(target)
        require(rev == revision and idle, "Stale or busy tab")
        self.invoke("write", target.split(":", 1)[1], command, body)


def drivers():
    if os.name == "nt":
        return {"win": Windows()}
    result = {"tmux": Tmux()}
    if sys.platform == "darwin":
        for app in ("terminal", "iterm"):
            if app in os.getenv("UTM_MAC", "").split(","):
                result[app] = Apple(app)
    return result


def driver(target):
    key = target.split(":")[0]
    require(key in drivers(), "Unsupported target")
    return drivers()[key]
