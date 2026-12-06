# CYBRA dashboard: GitHub → Oracle
This PR deploys only the loopback read-only dashboard, not NEURO, Parliament, wallets, financial operations or other components.

1. Review PR #6 and its CI before merging to main.
2. In Oracle instance instance-20261206-0100, confirm Running, SSH connectivity, ordinary Linux user, git, Python 3 and user systemd. For startup without login the server administrator must enable user lingering.
3. In repository Settings → Environments create environment `oracle` and configure approval rules as appropriate. Store OCI_HOST, OCI_USER, OCI_SSH_KEY and OCI_KNOWN_HOSTS in that environment. Verify the host key through a trusted server console, not an unverified network scan. Never commit credentials.
4. Set repository variable CYBRA_ORACLE_ENABLED=true only when ready. Run the workflow on main. Subsequent relevant main pushes trigger CI then deployment.
5. The deployment uses its own checkout ~/cybra-dashboard-deploy, checks the exact current main SHA, and runs the dashboard smoke test before starting the systemd user service.
6. Check service with systemctl --user status cybra-dashboard.service and curl http://127.0.0.1:8765/healthz on Oracle. Access remotely using an authenticated SSH tunnel; do not publish the unauthenticated dashboard directly.

## Termux
Install git, Python, Node.js and PM2, and obtain Termux:Boot from the same trusted distribution as Termux. After reviewing and updating your checkout run `bash ops/dashboard-autostart.sh`. Open Termux:Boot once and allow boot/background operation in Android settings. Dedicated PM2_HOME avoids replacing existing PM2 processes. Check with `PM2_HOME="$HOME/.cybra-dashboard-pm2" pm2 list`.

Neither the Oracle SSH credentials nor the actual Oracle host state can be inferred from the instance name. This change does not set secrets, merge the PR, or execute deployment.

## Independent VENV runtime
The dashboard uses a repository-local `.venv-dashboard` with the Python standard library only. No Oracle credentials or service manager are required for `bash ops/dashboard-autostart.sh --check` (smoke test) or `bash ops/dashboard-autostart.sh --foreground` (local server at http://127.0.0.1:8765; Ctrl+C stops it). On Debian/Ubuntu install the matching Python venv package if it is missing. The default `--autostart` mode uses the same interpreter with PM2 on Termux or user systemd on Linux. Do not start foreground mode while the managed dashboard is already using port 8765. This does not launch the remaining CYBRA modules.

## Core VENV readiness
Run `bash ops/core-venv.sh --prepare` to create an independent standard-library Python environment, or `bash ops/core-venv.sh --check` to compile Parliament, Executor, TODO planner, Orchestrator and NEURO if present. Results are syntax-only; missing NEURO is explicitly pending until its PR is integrated. No live executor, contract, wallet or daemon is started; dependencies and runtime side effects require separate review. Core VENV is separate from the dashboard runtime.

## Scheduled checks
GitHub Actions runs VENV diagnostics on the default branch every 10 minutes once this workflow is merged and enabled. Scheduled runs never deploy Oracle. GitHub may delay scheduled runs; this is not an exact real-time timer or a live executor cycle.
