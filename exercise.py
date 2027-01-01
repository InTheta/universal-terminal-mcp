"""Exercise only an explicitly identified synthetic terminal via real MCP stdio."""

import asyncio, json, sys, os, uuid
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import utm


async def main(target):
    script = Path(__file__).with_name("utm.py")
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(script), "serve"],
        env={
            k: v
            for k, v in os.environ.items()
            if k
            in (
                "UTM_SOCKET",
                "UTM_HOME",
                "LD_LIBRARY_PATH",
                "LOCALAPPDATA",
                "SystemRoot",
                "SYSTEMROOT",
                "USERNAME",
                "USERPROFILE",
                "PATH",
                "HOME",
                "TEMP",
                "TMP",
                "TMUX_TMPDIR",
            )
        },
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert {x.name for x in (await client.list_tools()).tools} == {
            "terminal_list",
            "terminal_read",
            "terminal_request",
            "terminal_status",
        }

        async def call(name, fail=False, **args):
            r = await client.call_tool("terminal_" + name, args)
            if fail:
                assert r.isError
                return
            if r.isError:
                raise RuntimeError(r.content[0].text[:100])
            return r.structuredContent or json.loads(r.content[0].text)

        assert not (await call("list"))["targets"]
        await call("read", True, target=target)
        utm.grant(target, "read")
        assert len((await call("list"))["targets"]) == 1
        read = await call("read", target=target)
        marker = "TEST" + uuid.uuid4().hex[:6]
        command = "echo " + marker
        args = dict(target=target, revision=read["revision"], command=command)
        await call("request", True, **args)
        utm.grant(target, "ask")
        assert read["prompt_candidate"], "no supported prompt"
        key = (await call("request", **args))["request"]
        assert marker not in (await call("read", target=target))["screen"]
        utm.grant(target, "off")
        assert (await call("status", request=key))["status"] == "revoked"
        utm.grant(target, "ask")
        key = (await call("request", **args))["request"]
        if os.name == "posix":
            import pexpect

            child = pexpect.spawn(
                sys.executable,
                [str(script), "review", key],
                encoding="utf8",
                timeout=12,
            )
            child.expect_exact("Type approve " + key + " > ")
            child.sendline("approve " + key)
            child.expect(pexpect.EOF)
            child.close()
            if child.exitstatus:
                raise RuntimeError(child.before[-400:])
        else:
            with utm.db() as c:
                row = dict(
                    c.execute("SELECT * FROM queue WHERE id=?", (key,)).fetchone()
                )
            utm.decide(key, row, True)
        assert (await call("status", request=key))["status"] == "submitted"
        for _ in range(10):
            await asyncio.sleep(0.3)
            final = await call("read", target=target)
            if marker in final["screen"].splitlines():
                break
        else:
            raise RuntimeError("echo output missing")
        await call("request", True, **args)
        utm.grant(target, "off")
        await call("read", True, target=target)
        print(
            "PASS",
            target.split(":")[0],
            "denial read grant queue revoke approve echo stale",
            flush=True,
        )


if __name__ == "__main__":
    if (
        len(sys.argv) != 3
        or sys.argv[1] != "--disposable-target"
        or not os.getenv("UTM_HOME")
    ):
        raise SystemExit("Use a new UTM_HOME and --disposable-target ID")
    asyncio.run(main(sys.argv[2]))
