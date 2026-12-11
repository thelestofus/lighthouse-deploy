import argparse
import os
from pathlib import Path
import re
import socket
import socketserver
import subprocess
import tempfile
import threading

from rollout import TARGETS, deploy, valid_digest


def approval_handler(service, digest):
    approved = f"{service} {digest}\n".encode()

    class Approval(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(10)
            if self.rfile.readline(160) != approved or self.server.used:
                self.wfile.write(b"DENIED\n")
                return
            self.server.used = True
            try:
                deploy(service, digest)
            except Exception as error:
                print(f"Deployment failed: {error}", flush=True)
                self.wfile.write(b"FAILED\n")
            else:
                self.wfile.write(b"HEALTHY\n")
                self.server.succeeded = True

    return Approval


def listen(label, socket_path):
    properties = [
        "DynamicUser=yes", "User=github-runner", "RuntimeDirectory=lighthouse-runner",
        "RuntimeDirectoryMode=0700", "WorkingDirectory=/run/lighthouse-runner",
        "NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectHome=yes",
        "PrivateTmp=yes", "PrivateDevices=yes", "ProtectKernelTunables=yes",
        "ProtectControlGroups=yes", "RestrictSUIDSGID=yes", "CapabilityBoundingSet=",
        "RestrictAddressFamilies=AF_UNIX AF_INET", "RuntimeMaxSec=40min",
        "IPAddressDeny=10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10 169.254.0.0/16 127.0.0.0/8 168.63.129.16/32",
        "IPAddressAllow=127.0.0.53/32",
        "InaccessiblePaths=-/run/docker.sock -/run/containerd -/etc/hackathon-garage -/etc/lighthouse-deploy",
        f"BindReadOnlyPaths={socket_path}:/run/lighthouse-approval.sock",
    ]
    command = ["sudo", "-n", "systemd-run", "--quiet", "--collect", "--wait", "--pty",
               "--unit=lighthouse-deploy-runner", "--setenv=HOME=/run/lighthouse-runner"]
    for item in properties:
        command.extend(["-p", item])
    script = Path(__file__).with_name("runner").joinpath("listen").read_text()
    subprocess.run([*command, "/bin/bash", "-c", script, "listen", label], check=True)


def main():
    parser = argparse.ArgumentParser(description="Approve one queued release from the deploy repository.")
    parser.add_argument("run_id")
    parser.add_argument("attempt")
    parser.add_argument("service", choices=TARGETS)
    parser.add_argument("digest")
    args = parser.parse_args()
    if not all(re.fullmatch(r"[1-9][0-9]*", value) for value in (args.run_id, args.attempt)):
        parser.error("Expected a numeric run ID and attempt")
    if not valid_digest(args.digest):
        parser.error("Expected an immutable sha256 digest")
    if socket.gethostname().split(".")[0] != "hack26-g6-vm02" or os.getuid() == 0:
        parser.error("Run as the deployment operator on hack26-g6-vm02")
    label = f"lighthouse-release-{args.run_id}-{args.attempt}"
    with tempfile.TemporaryDirectory() as directory:
        path = str(Path(directory) / "approval.sock")
        with socketserver.UnixStreamServer(path, approval_handler(args.service, args.digest)) as server:
            os.chmod(path, 0o666)
            server.used = server.succeeded = False
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                listen(label, path)
            finally:
                server.shutdown()
                thread.join()
            if not server.succeeded:
                raise SystemExit("The approved deployment did not complete")


if __name__ == "__main__":
    main()
