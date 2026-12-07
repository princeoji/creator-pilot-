# Deployment

The hosted studio requires a Linux machine with persistent disk and permission to run an always-on worker. Use the same Docker volume for the web and worker services on one host. SQLite in WAL mode provides durable single-host state. Keep private media on that volume, with time-limited signed access for Instagram ingestion. To mirror exports to private S3-compatible object storage, set a dedicated `STUDIO_S3_BUCKET` and unique `STUDIO_S3_PREFIX`, configure the provider region and `STUDIO_S3_ENDPOINT` if needed, and attach a credentials binding limited to that bucket prefix. Block public access and enable bucket encryption. Studio playback and publishing can fetch an artifact from the bucket if the local copy is missing. Test this configuration before relying on it for backups. The scheduler and database continue to use the persistent host volume.

1. Provision an authorized host with Docker Compose, at least 2 CPU cores, 4 GiB RAM, and room for models, media, and backups. Confirm the selected host and free allocation before provisioning.
2. Clone the tested revision. Configure the environment using [installation](setup.md) and keep publishing off. Run `docker compose up -d --build`.
3. Route the workspace's public HTTPS origin to `127.0.0.1:3000` with a TLS reverse proxy. For Caddy, use a site block containing `reverse_proxy 127.0.0.1:3000`. Set DNS to the host and configure that same origin in the studio and provider OAuth clients. Instagram's servers must be able to fetch the expiring media URL without a browser session or upstream authentication.
4. Check `GET /health` for a successful web response and worker heartbeat, sign in, configure the required read-only and AI integrations, and render and approve a test draft. Watch `docker compose logs -f web worker`.
5. Once an authorized test account is connected and you are ready to send a test post, set `ENABLE_PUBLISHING=true` and recreate the services. Run a private YouTube test first. Verify Instagram with an eligible account and explicit test-post authorization.
6. Check the external platform and the studio history. Record the deployed Git commit, deployment URL, platform IDs, and timestamp in the release record. Recheck the posting timezone, daily limit, pause control, and restart recovery before enabling autopilot.

## Maintenance

- Back up the SQLite database through SQLite's backup API or stop both services before taking a filesystem snapshot. Include the private media directory and keep the credential encryption key in a separate secure backup.
- Stop the worker before restoring a backup or rolling back. Restoring an older database can lose records of actual platform deliveries. Reconcile platform history before restarting publication.
- Preserve the `data` Compose volume across image rebuilds and upgrades. Monitor disk space and delete older artifacts from the workspace after export. Rendering runs independently of the scheduler. During long social uploads or platform processing, the scheduler heartbeat can become stale until the API call finishes.
- In a publish interruption, check the account's real upload history. The worker moves interrupted deliveries to review and retains any confirmed IDs. Leave publishing paused while investigating. When you find an uncertain post, enter its platform ID in Publishing history to verify it against the connected account.
- The Vercel project builds the original prototype from `index.html` and its legacy endpoints from `api/`. The always-on studio needs its own host and public HTTPS URL.
