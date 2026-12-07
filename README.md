# Creator Pilot

Creator Pilot is a single-operator studio for planning, producing, reviewing, and publishing vertical videos. The studio combines original scripts, Piper or eSpeak narration, stock footage or Drive clips, and word-timed subtitles. It keeps drafts, schedules, and delivery history on the server.

The [Vercel URL](https://creator-pilot-kappa.vercel.app/) serves the original browser-local prototype and the legacy provider endpoints. The integrated studio runs as a web service and a separate media and publishing worker. Both use a persistent data volume. See [deployment](docs/deployment.md) for hosting and [progress](PROGRESS.md) for the verification status.

## Start

1. Follow [installation](docs/setup.md) to configure an operator password, secrets, and optional models.
2. Run `docker compose up -d --build` from the repository on a Docker host with a persistent disk.
3. Open `http://localhost:3000` on that host. For remote access, set the HTTPS origin and configure the reverse proxy described in the deployment guide.

Publishing, paid provider use, and recurring content generation require explicit configuration. Publishing is disabled in the example environment. YouTube starts with private visibility.

- [User guide](docs/user-guide.md)
- [Security and data handling](docs/security.md)
- [Costs and quotas](docs/costs.md)
- [Integration status and Katran feature inventory](docs/integration-status.md)
