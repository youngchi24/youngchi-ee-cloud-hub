# Oracle deployment handoff

This repository now includes the Oracle Cloud ARM64 deployment files in `oracle/`. The application is prepared for a single Ubuntu 24.04 ARM64 Oracle VM behind Caddy HTTPS.

## Completed in the project files

- ARM64-compatible Python/Playwright Docker build setup.
- Docker Compose topology: private FastAPI container plus public Caddy HTTPS reverse proxy.
- Persistent application data mount at `./data` on the VM.
- Secret generation and deploy scripts.
- Backup helper for SQLite databases, messaging sessions, and app state.
- GitHub Actions workflow for a `linux/arm64` container build.

## Validation completed in the editing environment

- `pytest -q`: **24 passed**.
- Compose and workflow YAML syntax: passed.
- Oracle shell scripts: `bash -n` passed.

## Still requires your Oracle account and DNS

I cannot create resources inside your Oracle tenancy without you completing account sign-in and provisioning the VM. The project ZIP does not include cloud credentials and must not. After you create an Always Free A1 VM, point a DNS hostname at its public IP, update the repository, and follow `oracle/README.md`.

The ARM64 image has not yet been built in this environment because Docker/Buildx is unavailable here. Push the updated project to GitHub and run **Actions → Build Cloud Hub Oracle ARM64 Container**. Only deploy after that workflow succeeds.

Oracle Always Free capacity is limited and subject to its account and idle-instance rules. Keep off-VM backups; no free cloud host should be treated as your only copy of private messaging data.
