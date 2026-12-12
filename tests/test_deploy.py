import socket
import socketserver
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from rollout import deploy
from start_runner import approval_handler

OLD = "sha256:" + "1" * 64
NEW = "sha256:" + "2" * 64
OTHER = "sha256:" + "3" * 64


class Replicas:
    def __init__(self, second=OLD):
        self.state = {"vm01": OLD, "vm03": second}
        self.calls = []
        self.failure = None

    def execute(self, service, host, operation, *args):
        self.calls.append((host, operation, *args))
        if operation == "current":
            return self.state[host]
        expected, desired = args
        if self.state[host] not in (expected, desired):
            raise RuntimeError("Unexpected concurrent state")
        self.state[host] = desired
        if host == self.failure and desired == NEW:
            raise RuntimeError("Health check failed")
        return ""


class RolloutTests(unittest.TestCase):
    def test_preflight_then_ordered_healthy_replicas(self):
        replicas = Replicas()
        deploy("frontend", NEW, replicas.execute)
        self.assertEqual(replicas.calls, [
            ("vm01", "current"), ("vm03", "current"),
            ("vm01", "apply", OLD, NEW), ("vm03", "apply", OLD, NEW),
        ])

    def test_backends_update_only_the_application_host(self):
        for service in ("compliance", "learning", "integrations"):
            replicas = Replicas()
            replicas.state = {"vm02": OLD}
            deploy(service, NEW, replicas.execute)
            self.assertEqual(replicas.calls, [("vm02", "current"), ("vm02", "apply", OLD, NEW)])

    def test_failure_after_second_change_restores_both_in_reverse(self):
        replicas = Replicas("absent")
        replicas.failure = "vm03"
        with self.assertRaises(RuntimeError):
            deploy("frontend", NEW, replicas.execute)
        self.assertEqual(replicas.state, {"vm01": OLD, "vm03": "absent"})
        self.assertEqual(replicas.calls[-4:], [
            ("vm03", "current"), ("vm03", "apply", NEW, "absent"),
            ("vm01", "current"), ("vm01", "apply", NEW, OLD),
        ])

    def test_first_host_failure_does_not_update_second(self):
        replicas = Replicas()
        replicas.failure = "vm01"
        with self.assertRaises(RuntimeError):
            deploy("frontend", NEW, replicas.execute)
        self.assertFalse(any(c[:2] == ("vm03", "apply") for c in replicas.calls))
        self.assertEqual(replicas.state["vm01"], OLD)

    def test_unknown_preflight_state_blocks_all_updates(self):
        replicas = Replicas("latest")
        with self.assertRaises(ValueError):
            deploy("frontend", NEW, replicas.execute)
        self.assertEqual(len(replicas.calls), 2)

    def test_invalid_inputs_are_rejected_before_ssh(self):
        for service, digest in [("frontend", "latest"), ("unknown", NEW)]:
            with self.assertRaises(ValueError):
                deploy(service, digest, lambda *args: self.fail("Unexpected SSH call"))

    def test_concurrent_change_preserved_during_rollback(self):
        replicas = Replicas()

        def run(service, host, op, *args):
            if host == "vm03" and op == "apply":
                replicas.state["vm01"] = OTHER
                raise RuntimeError("Lost connection")
            return replicas.execute(service, host, op, *args)

        with self.assertRaises(RuntimeError):
            deploy("frontend", NEW, run)
        self.assertEqual(replicas.state["vm01"], OTHER)

    def test_operator_approval_only_accepts_exact_request_once(self):
        with tempfile.TemporaryDirectory() as path, patch("start_runner.deploy") as release:
            address = path + "/approval.sock"
            with socketserver.UnixStreamServer(address, approval_handler("frontend", NEW)) as server:
                server.used = server.succeeded = False
                for request, outcome in [(OLD, b"DENIED\n"), (NEW, b"HEALTHY\n"), (NEW, b"DENIED\n")]:
                    thread = threading.Thread(target=server.handle_request)
                    thread.start()
                    with socket.socket(socket.AF_UNIX) as client:
                        client.connect(address)
                        client.sendall(f"frontend {request}\n".encode())
                        self.assertEqual(client.recv(64), outcome)
                    thread.join(2)
                self.assertTrue(server.succeeded)
                release.assert_called_once_with("frontend", NEW)

    def test_target_refuses_shell_input_and_mutable_tags(self):
        for request in ["apply absent latest", "current; id", "current\nextra", "current extra"]:
            result = subprocess.run(["bash", "targets/release", "frontend", request])
            self.assertEqual(result.returncode, 64)
