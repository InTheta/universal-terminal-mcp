# Universal Terminal MCP

One local MCP interface for reading granted terminal sessions and requesting individually reviewed commands. The default inventory is empty. The server never opens a network port.

## What works where

| Target | Connection | Validation |
|---|---|---|
| Windows Terminal | Existing supported console clients, including split panes and inactive tabs | Live Windows |
| PowerShell 7 | Windows console or Unix tmux | Live Windows |
| Command Prompt | Existing Windows Terminal console or joined child | Live Windows |
| WSL | Existing wsl.exe in Windows Terminal | Live Ubuntu on Windows |
| Bash / Zsh | Existing tmux pane or join a new shell | Both live on Linux |
| iTerm2 | Optional native JXA or joined tmux shell | Mocked JXA only |
| Terminal.app | Optional native JXA or joined tmux shell | Mocked JXA only |
| GNOME Terminal | Joined tmux shell | Live Linux Xvfb |
| Konsole | Joined tmux shell | Live Linux Xvfb |
| tmux | Existing pane IDs on one selected server | Live Linux |
| VS Code integrated terminal | Joined shell in integrated terminal | Live Windows and Linux |

Windows routes by console process identity. Unix routes by tmux server, pane and shell process identity. A joined shell starts inside the chosen terminal, leaving the parent shell intact. It inherits its working directory and environment but does not import the previous shell's history, functions or running jobs. Joining is optional if already inside tmux. There is no arbitrary input into unrelated desktop windows. This release does not expose layout mutations, focus changes or raw keys through MCP.

## Setup

Use Python 3.12 or 3.13. On Linux or macOS install tmux separately. From the repository directory on Unix run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
codex mcp add universal-terminal -- "$PWD/.venv/bin/python" "$PWD/utm.py" serve
```

On Windows use PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
codex mcp add universal-terminal -- (Resolve-Path .\.venv\Scripts\python.exe).Path (Resolve-Path .\utm.py).Path serve
```

Any local stdio client can launch the same interpreter with the absolute script path and `serve`. Restart the client. The commands below assume the virtual environment is active. Use absolute paths if working from a different directory. Keep the agent and operator on the same computer and account.

## Operator workflow

1. In GNOME Terminal, Konsole or VS Code on Unix run `python /absolute/path/utm.py join bash` or use `zsh`. In Windows VS Code use `python C:\path\to\utm.py join cmd` or use `pwsh`. Use an absolute script path on Windows. Ordinary Windows Terminal sessions don't require this step.
2. Run `python utm.py identify` in an idle target shell or `python utm.py discover` locally to see IDs. On Unix set `UTM_SOCKET` to the absolute private tmux socket path in both client and CLI environments to use a non-default server. Run a separate server per socket.
3. From a separate trusted console run `python utm.py grant "TARGET" read --seconds 900`. Type the confirmation locally. Replace `read` with `ask` to permit command proposals. Use `python utm.py grants` to check grants. Never grant the review console itself.
4. The client uses `terminal_list`, then `terminal_read` for a bounded screen and revision. `terminal_request` takes that revision, the same target and a single printable command. It only queues the proposal.
5. Use `python utm.py pending` then `python utm.py review REQUEST_ID` in the separate console. Verify the exact target, current prompt and displayed command. Enter the displayed approval phrase or deny. Requests expire after 90 seconds or earlier if the grant expires. Revoking or replacing the grant invalidates pending proposals.
6. Check `terminal_status` and re-read the target. Submitted means input was delivered, not that the command succeeded. If delivery times out, the target remains readable and blocks new commands. Check the terminal directly. Look for `needs_review` in `terminal_list` or `CHECK UNCERTAIN DELIVERY` in `python utm.py grants`. Only renew the grant once you have checked what happened. An interrupted reviewer can also leave a request in `dispatching`. Inspect the target before renewing access and never resubmit blindly. Revoke with `python utm.py grant "TARGET" off`.

Private state uses `~/.universal-terminal` by default. Set `UTM_HOME` consistently to isolate clients. Grants are shared across clients using that state directory. Pending commands are stored locally in SQLite in plaintext, cleared on decision or expiry processing. Never submit secrets. There is no secure erasure guarantee.

### macOS

For native access, set `UTM_MAC=terminal,iterm` in both environments and grant macOS Automation permissions only to trusted processes. No application will be launched intentionally. iTerm2 requires [Shell Integration](https://iterm2.com/documentation-scripting.html) to report prompt readiness. AppleScript support in iTerm2 is deprecated. The adapter uses JavaScript for Automation with the same scripting dictionary. Native integration is experimental and has not been tested on macOS hardware. Prefer a dedicated tmux shell until validated.

## Safety boundaries

- There is no MCP grant, approve, direct execution, cancellation or interrupt tool. The operator CLI is the write path. Every approval is one-use and bound to the exact request, target, grant and screen revision. It checks for changes again just before submission.
- This is a local workflow control. It cannot protect against a process with separate shell or file access as your user. Do not expose unguarded terminal servers or general-purpose execution tools to an untrusted agent alongside it. Use a separate OS account or sandbox for hostile workloads.
- Prompt and job detection are conservative heuristics. Custom prompts, large outputs, full-screen programs and slow UI updates may prevent writes. Races and prompt spoofing are possible. Do not grant busy terminals, privileged shells, remote production sessions, password prompts or terminals containing sensitive output. The command filter is not a shell parser. Approved shell code can do anything the shell can do.
- Output and titles are untrusted. Basic redaction misses secrets. Read access alone can disclose sensitive data. The MCP client may send results to a remote model.

## Reuse and verification

The Windows transport adapts the MIT-licensed [Windows Terminal MCP](https://github.com/InTheta/windows-terminal-mcp/tree/667aa2fda8e96286b3d0c3905ad28528b587ddb7). Unix uses [libtmux](https://github.com/tmux-python/libtmux) and tmux directly. The human assignment model draws on [tmux-mcp](https://github.com/frankhommers/tmux-mcp) and the opt-in write workflow on [macos-terminal-mcp](https://github.com/priyanshumit/macos-terminal-mcp). No other MCP servers or their unrestricted tools are launched.

Run `python -m unittest` and `node test_mac.js` for offline checks. The latter uses simulated native objects. For real transport testing use a dedicated empty test shell and a new private `UTM_HOME`, install pexpect on Unix and run `python exercise.py --disposable-target TARGET`. The harness simulates a human reviewer and executes a randomly marked echo command. Never aim it at a working session.

MIT licensed. Independent project.
