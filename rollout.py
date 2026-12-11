import re
import subprocess
import sys

TARGETS = {
    "frontend": ("vm01", "vm03"),
    "learning": ("vm02", "vm03"),
    "compliance": ("vm02", "vm03"),
    "integrations": ("vm02", "vm03"),
}


def valid_digest(value):
    return re.fullmatch(r"sha256:[0-9a-f]{64}", value) is not None


def remote(service, host, *command):
    result = subprocess.run(
        ["ssh", "-F", "/etc/lighthouse-deploy/ssh_config", "-o", "BatchMode=yes",
         "-o", "StrictHostKeyChecking=yes", "-o", "ForwardAgent=no",
         "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10",
         "-o", "ServerAliveCountMax=3", f"{service}-{host}", *command],
        check=True, text=True, stdout=subprocess.PIPE, timeout=360,
    )
    return result.stdout.strip()


def deploy(service, digest, execute=remote):
    if service not in TARGETS or not valid_digest(digest):
        raise ValueError("Invalid service or digest")
    previous = {}
    attempted = []
    for host in TARGETS[service]:
        state = execute(service, host, "current")
        if state != "absent" and not valid_digest(state):
            raise ValueError(f"Unknown state on {host}")
        previous[host] = state
        print(f"{service} {host} previous={state} requested={digest}", flush=True)
    try:
        for host, state in previous.items():
            attempted.append(host)
            execute(service, host, "apply", state, digest)
            print(f"{host} healthy at {digest}", flush=True)
    except Exception:
        for host in reversed(attempted):
            try:
                current = execute(service, host, "current")
                if current == previous[host] == "absent":
                    continue
                if current not in (digest, previous[host], "absent"):
                    raise RuntimeError(f"Concurrent change on {host}")
                execute(service, host, "apply", current, previous[host])
                print(f"{host} restored to {previous[host]}", flush=True)
            except Exception as error:
                print(f"ROLLBACK REQUIRES ATTENTION on {host}: {error}", file=sys.stderr, flush=True)
        raise
