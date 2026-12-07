# Deployment

The hosted studio requires a Linux machine with persistent disk and permission to run an always-on worker. Use the same Docker volume for the web and worker services on one host. SQLite in WAL mode provides durable single-host state. Keep private media on that volume, with time-limited signed access for Instagram ingestion. To mirror exports to private S3-compatible object storage, set a dedicated `STUDIO_S3_BUCKET` and unique `STUDIO_S3_PREFIX`, configure the provider region and `STUDIO_S3_ENDPOINT` if needed, and attach a credentials binding limited to that bucket prefix. Block public access and enable bucket encryption. Studio playback and publishing can fetch an artifact from the bucket if the local copy is missing. Test this configuration before relying on it for backups. The scheduler and database continue to use the persistent host volume.

1. Provision an authorized host with Docker Compose, at least 2 CPU cores, 4 GiB RAM, and room for models, media, and backups. Confirm the selected host and free allocation before provisioning.
2. Clone the tested revision. Configure the environment using [installation](setup.md) and keep publishing off. Run `docker compose up -d --build`.
3. Route the workspace's public HTTPS origin to `127.0.0.1:3000` with a TLS reverse proxy. For Caddy, use a site block containing `reverse_proxy 127.0.0.1:3000`. Set DNS to the host and configure that same origin in the studio and provider OAuth clients. Instagram's servers must be able to fetch the expiring media URL without a browser session or upstream authentication.
4. Check `GET /health` for a successful web response and worker heartbeat, sign in, configure the required read-only and AI integrations, and use **Connected accounts → Integration checks** to record provider responses. Then render and approve a test draft. Watch `docker compose logs -f web worker`.
5. Once an authorized test account is connected and you are ready to send a test post, set `ENABLE_PUBLISHING=true` and recreate the services. Run a private YouTube test first. Verify Instagram with an eligible account and explicit test-post authorization.
6. Check the external platform and the studio history. Record the deployed Git commit, deployment URL, platform IDs, and timestamp in the release record. Recheck the posting timezone, daily limit, pause control, and restart recovery before enabling autopilot.

## Oracle Cloud Always Free

The [OCI stack](../deploy/oci/) creates an Ubuntu 24.04 Arm instance with 2 Ampere A1 OCPUs, 8 GB RAM, a 50 GB boot volume, and public IPv4 networking. It requires available Always Free compute, storage and network quota in the tenancy's home region. Oracle can reclaim idle Always Free instances and may report regional capacity limits. [Oracle Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)

1. In the Oracle Console, select the tenancy's home region. Upload the stack ZIP under **Resource Manager → Stacks → Create stack → .Zip file**. Use Terraform 1.5 or later. [Oracle stack upload steps](https://docs.oracle.com/en-us/iaas/Content/ResourceManager/Tasks/create-stack-local.htm)
2. Select the compartment. Use the deployment operator's public Ed25519 key, which can be populated in a handoff ZIP. Set the deployment source CIDR if known. Run Apply after confirming the tenancy has the necessary free capacity.
3. Give the authorized deployment operator the `public_ipv4` output. Connect as `ubuntu` and verify the SSH host key against the instance console before configuring the studio.
4. Install Docker with Compose v2 and a TLS reverse proxy, then complete the studio installation above. Keep ports 80 and 443 reachable for the proxy. The Studio container binds port 3000 to the host loopback interface.

## Maintenance

- Back up the SQLite database through SQLite's backup API or stop both services before taking a filesystem snapshot. Include the private media directory and keep the credential encryption key in a separate secure backup.
- Stop the worker before restoring a backup or rolling back. Restoring an older database can lose records of actual platform deliveries. Reconcile platform history before restarting publication.
- Preserve the `data` Compose volume across image rebuilds and upgrades. Monitor disk space and delete older artifacts from the workspace after export. Rendering runs independently of the scheduler. During long social uploads or platform processing, the scheduler heartbeat can become stale until the API call finishes.
- In a publish interruption, check the account's real upload history. The worker moves interrupted deliveries to review and retains any confirmed IDs. Leave publishing paused while investigating. When you find an uncertain post, enter its platform ID in Publishing history to verify it against the connected account. After fixing credentials or configuration, use **Retry unsubmitted deliveries** for the platforms that never received a submission.
- The Vercel project builds the original prototype from `index.html` and its legacy endpoints from `api/`. The always-on studio needs its own host and public HTTPS URL.
