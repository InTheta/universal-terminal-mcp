"""Bounded console access for the signed-in user's Windows Terminal clients."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import psutil
import win32api
import win32console as console
import win32file
import win32event

SHELLS = {
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "wsl.exe",
    "ssh.exe",
    "bash.exe",
    "ubuntu.exe",
    "ubuntu2404.exe",
}
USER = psutil.Process().username()
MAX_CHARS = 60000


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def identity(p):
    return f"{p.pid}-{int(p.create_time() * 1000000)}"


def is_terminal(p):
    if not p or p.name().lower() != "windowsterminal.exe" or p.username() != USER:
        return False
    return not p.exe().lower().endswith("windowsterminalpreview.exe") and any(
        Path(p.exe()).resolve().parent.name.lower().startswith(prefix)
        for prefix in (
            "microsoft.windowsterminal_",
            "microsoft.windowsterminalpreview_",
        )
    )


def joined(p):
    if not p or p.username() != USER or p.name().lower() != "python.exe":
        return False
    args = p.cmdline()
    return (
        len(args) == 4
        and args[2] == "join"
        and args[3] in ("cmd", "powershell", "pwsh", "bash", "zsh")
        and Path(args[1]).is_absolute()
        and Path(args[1]).resolve() == Path(__file__).with_name("utm.py").resolve()
    )


def join(path):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Requires an interactive terminal")
    child = subprocess.Popen([path])
    print(
        "Joined child shell",
        child.pid,
        ". Use discover in a separate console.",
        flush=True,
    )
    child.wait()


def sessions():
    result = []
    for parent in psutil.process_iter(["name"]):
        try:
            if (parent.info["name"] or "").lower() not in (
                "windowsterminal.exe",
                "python.exe",
            ) or not (is_terminal(parent) or joined(parent)):
                continue
            for p in parent.children():
                try:
                    if p.name().lower() in SHELLS and p.username() == USER:
                        result.append(
                            dict(
                                session=identity(p),
                                terminal_pid=parent.pid,
                                client=p.name(),
                            )
                        )
                except psutil.Error:
                    continue
        except psutil.Error:
            continue
    return result


def resolve(sid):
    check(re.fullmatch(r"\d{1,10}-\d{12,18}", sid), "Invalid session reference")
    proc = psutil.Process(int(sid.split("-")[0]))
    check(
        identity(proc) == sid
        and proc.username() == USER
        and proc.name().lower() in SHELLS
        and (is_terminal(proc.parent()) or joined(proc.parent())),
        "Stale or unsupported session",
    )
    return proc


def clean(text):
    text = re.sub(
        r"(?i)\b(bearer|password|token|api[_-]?key|secret|authorization)([=: \t]+)(?:bearer +)?[^\s]+",
        r"\1\2[redacted]",
        text,
    )
    return re.sub(r"(?:gh[pousr]_|github_pat_|sk-)[\w-]{12,}", "[redacted]", text)


def idle(line):
    # Conservative supported prompt forms, including an optional ANSI-free user@host prefix.
    return bool(
        re.fullmatch(
            r"(?:PS [^\r\n>]{1,512}> |[A-Za-z]:\\[^>\r\n]*> ?|(?:[\w.-]+@[\w.-]+:[^\r\n$#]+|(?:ba)?sh-[\d.]+)?[$#] )",
            line,
        )
    )


def valid_command(command):
    check(
        0 < len(command) <= 1024
        and command.strip()
        and all(c.isprintable() and ord(c) <= 0xFFFF for c in command),
        "Supply one printable command of 1 to 1024 BMP characters",
    )
    check(clean(command) == command, "Do not pass secrets to a command tool")


def handle(name):
    raw = win32file.CreateFile(name, 0xC0000000, 3, None, 3, 0, None)
    return console.PyConsoleScreenBufferType(raw.Detach())


def records(text):
    keys = []
    for letter in text:
        for down in (True, False):
            k = console.PyINPUT_RECORDType(1)
            k.KeyDown = down
            k.RepeatCount = 1
            k.Char = letter
            k.VirtualKeyCode = 13 if letter == "\r" else 0
            keys.append(k)
    return keys


def snapshot(proc, out, inp):
    sid = identity(proc)
    info = out.GetConsoleScreenBufferInfo()
    cur, size = info["CursorPosition"], info["Size"]
    width = size.X
    start = max(0, cur.Y + 1 - min(500, MAX_CHARS // max(width, 1)))
    check(0 < width <= 4096 and cur.Y >= start, "Unsupported dimensions")
    rows = []
    for i in range(start, cur.Y + 1, max(1, 8192 // width)):
        count = min(cur.Y - i + 1, max(1, 8192 // width))
        part = out.ReadConsoleOutputCharacter(count * width, console.PyCOORDType(0, i))
        rows.extend(part[j : j + width] for j in range(0, len(part), width))
    line = rows[-1][: cur.X]
    if not idle(line):
        prefix = ""
        for prior in reversed(rows[:-1][-12:]):
            if ">" in prior:
                break
            prefix = prior + prefix
            if idle(prefix + line):
                line = prefix + line
                break
    tail = rows[-1][cur.X :]
    text = "\n".join(row.rstrip() for row in rows)
    ids = set(console.GetConsoleProcessList()) - {os.getpid()}
    check(proc.pid in ids, "Console changed")
    if joined(proc.parent()):
        check(proc.parent().pid in ids, "Launcher no longer attached")
        ids -= {x.pid for x in proc.parents()}
    peers = sorted(ids - {proc.pid})
    other = [psutil.Process(i) for i in peers]
    clients = [p.name().lower() for p in other]
    descendants = proc.children(recursive=True)
    allowed = {"ssh.exe", "wsl.exe"}
    if "wsl.exe" in clients:
        descendants = [
            p
            for p in descendants
            if p.name().lower() not in ("wslhost.exe", "conhost.exe")
        ]
    known = all(x.name().lower() in allowed and x.pid in ids for x in descendants)
    known &= all(
        x in [d for d in descendants] and x.name().lower() in allowed for x in other
    )
    client = proc.name().lower()
    known &= client in SHELLS and not (
        "ssh.exe" in clients and clients.count("ssh.exe") > 1
    )
    known &= not any(
        p.name().lower() in {"wsl.exe", "ssh.exe"} and p.pid not in ids
        for p in descendants
    )
    queued = inp.GetNumberOfConsoleInputEvents()
    title = console.GetConsoleTitle()
    signal = [sid, width, cur.X, cur.Y, sorted(ids), text, inp.GetConsoleMode(), title]
    rev = hashlib.sha256(json.dumps(signal).encode()).hexdigest()
    prompt = idle(line) and not tail.strip()
    return dict(
        session=sid,
        title=clean(title[:200]),
        client=client,
        attached_clients=clients,
        revision=rev,
        screen=clean(text),
        prompt_candidate=bool(prompt and known and not queued),
        pending_input=bool(queued),
        other_job=not known,
        rows=len(rows),
        columns=width,
    )


def worker(req):
    proc = resolve(req["sid"])
    try:
        console.FreeConsole()
    except Exception:
        pass
    console.AttachConsole(proc.pid)
    try:
        out, inp = handle("CONOUT$"), handle("CONIN$")
        state = snapshot(proc, out, inp)
        if req["action"] == "read":
            return state
        check(req["action"] == "submit", "Unexpected action")
        valid_command(req["command"])
        check(
            req["revision"] == state["revision"] and state["prompt_candidate"],
            "Changed screen, busy client, input pending or unsupported prompt",
        )
        time.sleep(0.35)
        check(
            proc.is_running() and identity(resolve(req["sid"])) == req["sid"],
            "Process changed",
        )
        confirm = snapshot(proc, out, inp)
        check(
            state["revision"] == confirm["revision"] and confirm["prompt_candidate"],
            "Console changed during preflight",
        )
        keys = records(req["command"] + "\r")
        check(not inp.GetNumberOfConsoleInputEvents(), "Input pending")
        check(
            inp.WriteConsoleInput(keys) == len(keys),
            "Partial input. Inspect without retrying.",
        )
        return dict(session=req["sid"], submitted=True, completed=None)
    finally:
        console.FreeConsole()


def request(sid, action="read", **kwargs):
    resolve(sid)
    mutex = win32event.CreateMutex(None, False, "Local\\TerminalMCP-" + sid)
    try:
        status = win32event.WaitForSingleObject(mutex, 3000)
        check(status in (0, 128), "Console in use by another request")
        try:
            check(status == 0, "Previous call interrupted. Inspect the pane.")
            data = json.dumps(dict(sid=sid, action=action, **kwargs)).encode("ascii")
            p = subprocess.run(
                [sys.executable, str(Path(__file__).resolve())],
                input=data,
                capture_output=True,
                timeout=7,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            check(
                p.returncode == 0 and p.stdout,
                "Console unavailable. Inspect before retrying.",
            )
            result = json.loads(p.stdout)
            check("error" not in result, result.get("error", "Error"))
            return result
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        win32api.CloseHandle(mutex)


if __name__ == "__main__":
    req = json.loads(sys.stdin.buffer.read())
    try:
        result = worker(req)
    except ValueError as e:
        result = {"error": str(e)}
    except Exception:
        result = {
            "error": "Console access failed. Check ownership, visibility and process lifetime."
        }
    print(json.dumps(result))
