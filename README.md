# Lighthouse deploy

This private repository controls releases inside the hackathon network. Application repositories run CI on GitHub-hosted runners and publish scanned Linux images to GHCR. A release uses the immutable digest printed by the successful application CI run.

## Approve a release

1. Verify the application CI run, source commit, package owner and exact digest. Dispatch **Deploy approved digest** on `main` with the service name and digest. Record the run ID and attempt. Check that the queued workflow uses the reviewed commit on the default branch.
2. On `hack26-g6-vm02`, use a reviewed checkout of this repository as the deployment operator. Verify the destination hosts, the change approval and the rollback window. From that checkout run `python3 start_runner.py RUN_ID ATTEMPT SERVICE sha256:DIGEST` with the actual values.
3. At the hidden prompt, enter a short-lived runner registration token issued by GitHub under this repository's **Settings → Actions → Runners**. The registration is scoped to one job. Each attempt uses its own label.
4. The runner requests the exact approved service and digest over a local Unix socket. The operator process holds the SSH keys and executes the rollout. A different request or a replay fails. The runner process has a temporary user, no Docker access and private-network traffic blocked. The runner exits after one job and systemd removes its working directory. Retain the operator output and Actions run URL with the release record.

Application PRs run on GitHub-hosted machines. Limit write access here to release operators. Review changes to this repository before using its checkout on the VM. Treat the run-specific label as routing only. The operator's one-time approval binds the actual release inputs.

## Provisioning for the first live release

Provision the following on the VMs in a separately approved infrastructure change. The workflow stays queued until an operator starts its runner.

- On vm02, provide Python 3, sudo access for the operator's transient systemd unit, and systemd with cgroup IP filtering. The runner requires HTTPS access to GitHub and DNS resolution through the local stub. Keep registration tokens out of files and command arguments.
- Install `targets/ssh_config` as root-owned `/etc/lighthouse-deploy/ssh_config` on vm02. Verify the target host key fingerprints through the Bastion and populate `/etc/lighthouse-deploy/known_hosts`. Give the operator read access to a separate private key per service under `/etc/lighthouse-deploy/keys/lighthouse-SERVICE`. Keep the keys out of GitHub. The frontend targets vm01 then vm03. The backend services target vm02.
- On each target, install `targets/release`, `targets/compose-release` and `targets/ssh-command` under their original names as root-owned executable files in `/usr/local/libexec/lighthouse-deploy/`. Give each service a dedicated SSH login with a locked password, root-managed authorized keys, and no Docker group membership. Restrict its key to vm02, a forced command for that service and no forwarding. For the frontend the key options are `restrict,from="10.208.1.24",command="/usr/local/libexec/lighthouse-deploy/ssh-command frontend"`. Permit its SSH account to run only `/usr/local/libexec/lighthouse-deploy/release frontend *` via passwordless sudo. Validate the rule with `visudo`.
- On each target, install a root-owned Compose file at `/etc/lighthouse-deploy/SERVICE/compose.yaml`. The service key must match the service name and its image must resolve to `${LIGHTHOUSE_IMAGE}`. The image or Compose service must define a readiness health check. Restrict write access to its directory and dependencies to root. Configure pull-only access to its private GHCR package on the target. Environment files, host keys and registry credentials stay on the host.
- `targets/frontend.compose.yaml` binds the frontend to loopback port 8080. Verify port availability and plan the existing edge proxy route before exposing it to participants. Backend Compose files depend on the applications' runtime contracts, health endpoints, database migrations and secrets. Verify compatibility with the previous version before release.

## Health and rollback

The operator reads the installed digest on each target before applying a release. Each target takes a per-service lock, checks the expected digest, pulls the approved image, applies only its service and verifies Docker health. The second host starts updating only after the first passes.

On failure or a lost SSH response, the operator re-reads each attempted host in reverse order. It restores the previous digest, or removes a failed first installation that previously reported `absent`. A conflicting third digest stops recovery on that host. An unreachable host or failed rollback is reported explicitly. If the operator process or vm02 itself is lost, inspect both targets using the recorded previous digests before retrying. Database migration rollback is a separate application operation.

Run `python3 -m unittest discover -s tests -v` and `shellcheck runner/listen targets/release targets/compose-release targets/ssh-command tests/compose-rollout` to validate changes locally.

For the existing named Compose projects, link the root-owned live manifest as /etc/lighthouse-deploy/SERVICE/installed-compose.yaml on each target. Install pin_image.py beside compose-release. The target locks the manifest directory, updates its image pin atomically and starts the selected service using the original project and configuration.
