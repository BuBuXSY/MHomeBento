"""Real local Docker/Compose smoke for the disposable GitHub hosted runner.

No production devices, real accounts, remote Docker engine or broad host binding.
Tests standalone and demo, authenticated MCP, owner-private persistent config,
recreate, and staged image-switch/rollback using a second tag of the same bytes.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from urllib import error, request

import container_backend as c
from lite_backend import docker_diag
from mcp_client import READ_TOOLS, ReadLink


def command(*args, timeout=120):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        # This smoke uses fixture-only config; command diagnostics contain no
        # bearer values or appliance details.
        raise RuntimeError("Local Docker fixture failed: " + args[0] + " " + args[-1] + "\n" + r.stderr[-3000:])
    return r.stdout.strip()


def compose(project, file="compose.yaml"):
    return ("docker", "compose", "--project-directory", str(project), "-f", str(project / file))


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def verify_compose(cmd, port, meta):
    rendered = json.loads(command(*cmd, "config", "--format", "json"))
    service = rendered["services"]["gateway"]
    published = service["ports"]
    if (len(published) != 1 or published[0].get("host_ip") != "127.0.0.1"
            or str(published[0].get("published")) != str(port) or int(published[0]["target"]) != 9271
            or not service.get("read_only") or service.get("privileged") or service.get("network_mode") == "host"
            or service.get("user") != f"{meta['uid']}:{meta['gid']}"
            or service.get("image") != meta["image"]):
        raise RuntimeError("Generated Compose is not the required local non-root service")
    mounts = service["volumes"]
    if len(mounts) != 1 or mounts[0].get("target") != "/config" or mounts[0].get("read_only") is not True:
        raise RuntimeError("Unexpected volumes in generated Compose")


def verify_container(cmd, port, meta):
    ident = command(*cmd, "ps", "-q", "gateway")
    inspect = json.loads(command("docker", "inspect", ident))[0]
    host = inspect["HostConfig"]
    binds = host["PortBindings"]["9271/tcp"]
    mounts = [m for m in inspect["Mounts"] if m["Type"] == "bind"]
    if (len(binds) != 1 or binds[0]["HostIp"] != "127.0.0.1" or binds[0]["HostPort"] != str(port)
            or not host["ReadonlyRootfs"] or host["Privileged"] or host.get("NetworkMode") == "host"
            or "ALL" not in [x.upper() for x in host["CapDrop"]]
            or not any(x.startswith("no-new-privileges") for x in host["SecurityOpt"])
            or len(mounts) != 1 or mounts[0]["Destination"] != "/config" or mounts[0]["RW"]
            or inspect["Config"]["Image"] != meta["image"]
            or inspect["State"]["Health"]["Status"] != "healthy"):
        raise RuntimeError("Actual container isolation/health did not match generated configuration")
    if command("docker", "exec", ident, "python", "-c", "import os;print(os.getuid())") != str(meta["uid"]):
        raise RuntimeError("Actual container is not the non-root owner")
    image_contents = command("docker", "exec", ident, "python", "-c",
                             "from pathlib import Path; print(','.join(p.name for p in Path('/app').glob('*.token')))")
    if image_contents:
        raise RuntimeError("Unexpected credentials in image code directory")
    return ident


def denied(url, headers, expected):
    data = b'{"jsonrpc":"2.0","id":5,"method":"tools/list"}'
    op = request.build_opener(request.ProxyHandler({}))
    req = request.Request(url, data=data, headers={"Content-Type": "application/json", **headers})
    try:
        with op.open(req, timeout=5):
            raise RuntimeError("Unauthenticated or disallowed Host/Origin unexpectedly accepted")
    except error.HTTPError as exc:
        if exc.code != expected:
            raise RuntimeError("Unexpected auth response status") from None


def verify_mcp(project, port, mode):
    tokenfile = project / "config/read.token"
    url = f"http://127.0.0.1:{port}/mcp"
    link = ReadLink(url, tokenfile)
    report = link.check()
    expected = {"get_gateway_info", "get_connection_status"} if mode == "standalone" else set(READ_TOOLS)
    if set(report["read_tools"]) != expected or report["advertised_write_tools"] or report["connection"] != "verified":
        raise RuntimeError("Unexpected read-only MCP catalog")
    if mode == "standalone" and (report.get("home_access_verified") is not False
                                  or report.get("authorization") != "awaiting_official_authorization"):
        raise RuntimeError("Independent mode falsely claims a real account")
    if mode == "demo":
        state = link.decode_tool(link.remote_tool("get_device_state", {"device_id": "living_room_light"}))
        if state.get("state") not in {"on", "off"}:
            raise RuntimeError("Demo state not reported")
    failed = link.rpc("tools/call", {"name": "set_device", "arguments": {
        "device_id": "living_room_light", "operation": "power", "value": True}})
    if not failed.get("isError"):
        raise RuntimeError("Read-only credential unexpectedly allowed device action")
    auth = {"Authorization": "Bearer " + tokenfile.read_text().strip()}
    denied(url, {}, 401)
    denied(url, {"Authorization": "Bearer wrong"}, 401)
    denied(url, {**auth, "Host": "evil.invalid"}, 403)
    denied(url, {**auth, "Origin": "https://evil.invalid"}, 403)
    readiness = json.loads(command(sys.executable, "status_watch.py", "--once", "--jsonl",
                                   "--url", url, "--token-file", str(tokenfile)))
    expected_status = "authorization_pending" if mode == "standalone" else "simulation"
    if (readiness.get("status") != expected_status or readiness.get("ready") is not True
            or readiness.get("real_directory_verified") is not False or readiness.get("physical_verification") is not False):
        raise RuntimeError("Host-side readiness observer gave an incorrect status")


def run_fixture(root, image, mode):
    project = root / mode
    port = free_port()
    preview = c.prepare(project, mode=mode, port=port, image=image)
    if not preview["preview_only"] or project.exists():
        raise RuntimeError("Preview mutated fixture")
    c.prepare(project, mode=mode, port=port, image=image, apply=True)
    meta = json.loads((project / "deployment.json").read_text())
    cmd = compose(project)
    verify_compose(cmd, port, meta)
    original = {name: (project / name).read_bytes() for name in ("config/config.json", "config/read.token")}
    try:
        command(*cmd, "up", "-d", "--wait", "--wait-timeout", "90")
        first = verify_container(cmd, port, meta)
        verify_mcp(project, port, mode)
        # Remove and recreate only our disposable service. The read-only bind
        # directory remains outside the container and retains the same token.
        command(*cmd, "down")
        command(*cmd, "up", "-d", "--wait", "--wait-timeout", "90")
        second = verify_container(cmd, port, meta)
        if first == second:
            raise RuntimeError("Recreate did not replace fixture container")
        verify_mcp(project, port, mode)
        if mode == "demo":
            # Exercise actual Compose target-image switch and rollback with a
            # second *tag of the same tested image*. This is not a version or
            # config migration; it tests the staging/service mechanics only.
            target = image + "-next"
            command("docker", "image", "tag", image, target)
            c.upgrade_preview(project, target, apply=True)
            next_cmd = compose(project, "compose-next.yaml")
            next_meta = json.loads((project / "deployment-next.json").read_text())
            verify_compose(next_cmd, port, next_meta)
            command(*next_cmd, "up", "-d", "--wait", "--wait-timeout", "90")
            verify_container(next_cmd, port, next_meta)
            verify_mcp(project, port, mode)
            command(*cmd, "up", "-d", "--wait", "--wait-timeout", "90")
            verify_container(cmd, port, meta)
            verify_mcp(project, port, mode)
        for name, value in original.items():
            if (project / name).read_bytes() != value:
                raise RuntimeError("Persistent private config/credential changed during recreate")
        return {"edition": mode, "mcp": "verified", "nonroot_loopback_readonly": True,
                "recreated": True, "credential_preserved": True,
                "same_image_tag_switch_and_rollback_tested": mode == "demo"}
    finally:
        command(*cmd, "down")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--image", required=True)
    a = p.parse_args()
    if os.getenv("GITHUB_ACTIONS") != "true" or not os.getenv("RUNNER_TEMP"):
        raise RuntimeError("Only a disposable GitHub hosted CI fixture")
    root = a.root
    if root.parent.resolve() != Path(os.environ["RUNNER_TEMP"]).resolve() or root.exists():
        raise RuntimeError("Use a new dedicated directory under runner temp")
    report = docker_diag()
    if not report["local_engine_verified"] or not report.get("compose_available"):
        raise RuntimeError("No verified local Docker engine/Compose")
    root.mkdir(mode=0o700)
    print(json.dumps([run_fixture(root, a.image, mode) for mode in ("standalone", "demo")],
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
