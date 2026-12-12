# Cloud Hub on Oracle Cloud Always Free (ARM64)

This deployment uses one Ubuntu 24.04 ARM64 VM, Docker Compose, and Caddy for automatic HTTPS. The FastAPI service listens only on the private Compose network; Caddy exposes ports 80/443. App state is stored in `../data` on the VM and survives container rebuilds.

> **Cost and availability:** Oracle currently lists 2 OCPUs and 12 GB RAM total for Always Free Ampere A1 compute, plus 200 GB total block-volume capacity in the tenancy's home region. Always verify the Console labels the VM and boot volume **Always Free** before creating it. Capacity can be unavailable. Oracle can reclaim an Always Free instance if CPU, network, and (for A1) memory usage all remain below its idle thresholds for a 7-day period. Always Free therefore is not a contractual 24/7 availability guarantee. Keep off-server backups.

## 1. Create the Oracle VM

1. Create or sign in to one Oracle Cloud Free Tier account: <https://www.oracle.com/cloud/free/>.
2. In the Console, select your tenancy's **home region**. Always Free compute and block-volume allowances apply in that region.
3. Open **Compute → Instances → Create instance**.
4. Choose a clear instance name such as `cloud-hub`.
5. Choose **Ubuntu 24.04 ARM64 / aarch64** as the image.
6. Change the shape to **VM.Standard.A1.Flex**. Allocate **2 OCPUs and 12 GB memory** total (the Always Free A1 ceiling). Make sure the UI still marks the shape as **Always Free**.
7. Use a **50 GB** boot volume. The tenancy's free boot/block volume pool is 200 GB total; do not add paid block volumes or backups beyond that allowance.
8. Create or select a public subnet with an Internet Gateway and route to it. Assign an ephemeral public IPv4 address. Download and keep the SSH private key safe.
9. Create the instance. If you see `Out of host capacity`, try another availability domain if offered or retry later; do not select a paid shape just to get past it.

Oracle's official limits and reclamation criteria are documented here: <https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm>.

## 2. Open only the required network ports

In the instance's VCN **Security List** or attached **Network Security Group**, add ingress rules:

| Source | Protocol | Destination port | Purpose |
|---|---|---:|---|
| Your current public IP `/32` | TCP | 22 | SSH administration |
| `0.0.0.0/0` | TCP | 80 | HTTP challenge / HTTPS redirect |
| `0.0.0.0/0` | TCP | 443 | Cloud Hub HTTPS and WebSockets |
| `0.0.0.0/0` | UDP | 443 | Optional HTTP/3 |

Do **not** open port 7860 to the internet. The compose file does not publish it publicly. Keep outbound internet access enabled so Docker can fetch images and Caddy can obtain TLS certificates.

If Ubuntu's UFW is enabled, allow OpenSSH, 80/tcp, 443/tcp and 443/udp before enabling it. Never enable UFW remotely before allowing the SSH port you actually use.

## 3. Point a hostname at the VM

You need a DNS hostname for automatic HTTPS. Use a domain you own or a free dynamic-DNS hostname (for example, a DuckDNS hostname). Create an **A** record pointing to the VM's public IPv4 address. Wait until DNS resolves to that address before deploying. Do not put `https://` in the hostname field.

Caddy obtains and renews the TLS certificate automatically. Ports 80 and 443 must be reachable from the public internet for the standard ACME HTTP/TLS validation flow.

## 4. SSH into Ubuntu and install Docker

On Windows PowerShell (change the key path and public IP):

```powershell
ssh -i "$env:USERPROFILE\Downloads\oracle-cloud-key.key" ubuntu@YOUR_PUBLIC_IP
```

On the VM, install Docker Engine and the Compose plugin using the official Docker Ubuntu repository:

```bash
sudo apt update
sudo apt install -y git
```

Then clone your GitHub repository (replace the URL if your repository name changes):

```bash
git clone https://github.com/youngchi24/youngchi-ee-cloud-hub.git
cd youngchi-ee-cloud-hub
```

Upload/commit the contents of the supplied Oracle-ready project ZIP to this same repository first, so the Oracle folder and ARM64 Dockerfile are present on `main`.

Run the included installer:

```bash
sudo bash oracle/prepare-ubuntu.sh
```

This uses Docker's official Ubuntu apt repository and supports Ubuntu 22.04/24.04 on ARM64. Official instructions: <https://docs.docker.com/engine/install/ubuntu/>.

## 5. Configure Cloud Hub secrets and hostname

From the repository root:

```bash
bash oracle/configure.sh
```

Enter the DNS hostname and email for Caddy, then choose a strong Cloud Hub password of at least 16 characters. The script generates a random `API_SECRET`, writes `oracle/.env` with mode `0600`, and does not print the secrets.

Never commit or share `oracle/.env`. The `.gitignore` excludes it.

## 6. Deploy

From the repository root:

```bash
sudo bash oracle/deploy.sh
```

The script validates Compose configuration, prepares the persistent data directory, builds the ARM64 Docker image on the VM, pulls Caddy, and starts both containers.

Watch startup logs:

```bash
sudo docker compose --env-file oracle/.env -f oracle/compose.yaml logs -f --tail=100
```

Check service status:

```bash
sudo docker compose --env-file oracle/.env -f oracle/compose.yaml ps
```

Check the local health endpoint from the VM:

```bash
sudo docker compose --env-file oracle/.env -f oracle/compose.yaml exec cloud-hub \
  python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:7860/healthz').read().decode())"
```

Then open `https://YOUR_HOSTNAME/` in your browser. Caddy may need a minute to obtain the first certificate. The dashboard login password is the `HUB_PASSWORD` you entered.

The Android companion must be configured with this exact HTTPS origin, e.g. `https://cloudhub-example.duckdns.org`. In the web dashboard, open **Devices & SMS**, generate a one-time pairing code, and enter the URL plus code in the companion.

## 7. Updating the server after GitHub changes

From the repository root on the VM:

```bash
git pull
sudo bash oracle/deploy.sh
```

## 8. Backups

Run from the repository root:

```bash
sudo bash oracle/backup.sh
```

This briefly stops the app to create a consistent archive of `data/`, including SQLite databases, platform sessions, and uploaded cookies. Copy the archive off the VM and protect it as sensitive data. It contains authentication sessions and personal messages.

## 9. Troubleshooting

- **Caddy certificate fails:** check DNS A record, public IP, VCN/NSG ingress TCP 80/443, and that no other process occupies those ports. Review `cloud-hub-caddy` logs.
- **Container build fails on ARM64:** inspect the first failing Docker build step. The included `Build Cloud Hub Oracle ARM64 Container` GitHub Actions workflow can also run an emulated ARM64 build when manually triggered.
- **Health check fails:** inspect `cloud-hub` logs. Check that `HUB_PASSWORD`, `API_SECRET`, `ENVIRONMENT=production`, and `/var/lib/cloud-hub` are configured.
- **Companion cannot pair:** use the public HTTPS URL, not the VM IP or port 7860; generate a fresh pairing code because codes expire after 15 minutes and are single-use.
- **Lost sessions/data:** restore the private backup archive into `data/` with the app stopped, then restart Compose.

## Scope and limits

This package prepares the existing FastAPI + Android companion project for Oracle ARM64 hosting. It does not create your Oracle account, provision an OCI VM, assign DNS, obtain a TLS certificate, or perform a live deployment on your behalf. Physical SIM features still require Android permissions and real-device verification. Screen sharing still follows Android MediaProjection consent rules.
