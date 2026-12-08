# Creator Pilot progress

Audit started 2026-12-07. The starting GitHub main revision was `fd5b3e8cb106591c49dcc6a1a0c4e017a533d0bb`. Vercel reported production deployment `dpl_7zhRmBZvF7yNHVYHeLumWJbjfqqc` ready on that revision. The production alias returned HTTP 200 and displayed the original dashboard. Vercel reports SSO protection with custom-domain exceptions.

## Milestone tracker · 5 of 12

- [x] Existing GitHub repository and current history verified.
- [x] Initial dashboard available.
- [x] Baseline suite rerun against starting HEAD. Five tests passed.
- [x] Initial and current-at-audit Vercel prototype deployment verified.
- [ ] Live AI API verification. Structured Gemini, Groq fallback and hook generation implemented. Provider keys required for live tests.
- [ ] Live Trend Finder verification. Regional YouTube discovery and niche/channel comparisons implemented. YouTube API key required for live verification.
- [x] Local video render, voiceover, and synchronized subtitle pipeline. Piper, faster-whisper and FFmpeg produced 1080 × 1920 H.264/AAC with timed captions in a two-scene fixture. Pexels acquisition still needs a live key.
- [ ] Live Drive integration. OAuth, encrypted storage, folder browsing, import and duplicate tracking implemented. Google consent and a test folder required.
- [ ] Live Instagram Reels integration. Publishing has a signed media route and container processing. Meta app configuration, eligible account consent, and HTTPS worker host required.
- [ ] Live YouTube Shorts integration. OAuth and resumable upload integrated. Google OAuth configuration and authorized private upload required.
- [ ] Production cloud scheduling and autopilot. Recurrence, daily limits, approval threshold, explicit opt-in, pause, delivery deduplication and recovery implemented and tested locally. Always-on host required.
- [ ] Final end-to-end acceptance. Includes live APIs and authorized publishing on the production revision.

## Studio verification

- The model-backed suite passed 27 tests, including two local media renders, authentication, OAuth callback forgery checks, timezone/DST handling, mock publishing, partial-success persistence, restart recovery, signed Instagram privacy callbacks, private access-request review, and object-storage streaming with a local stub.
- Headless Chromium checks passed at 1366 and 390 pixels for sign-in, navigation, real voice and video previews, draft metadata editing, approval, persistent settings, and sign-out. Mobile Chromium also verified access requests and the integration setup screen.
- The web and worker returned healthy from the same temporary Cloud workspace. GitHub Actions built the Docker image, ran Compose on a shared persistent volume, confirmed both services were healthy, and synthesized Hindi speech as the non-root service user. [Container and smoke checks](https://github.com/princeoji/creator-pilot-/actions/runs/47914472783)

## Additional boundaries and remaining work

The integrated studio is private and single-operator. The public access-request form is available behind an opt-in host setting. Automatic invitations and multi-user signup remain outstanding. The app has a signed Instagram data-deletion callback and confirmation route, with platform verification pending. Media artifacts are on a private persistent volume. Optional private S3-compatible storage has been added. The Oracle Cloud stack passed Terraform validation against the OCI provider. Applying it requires the owner's tenancy access and remaining Always Free capacity. A host utility now initializes a private environment file and verifies web readiness, worker health and dashboard access before rollout. An external bucket and permanent production worker are still pending. The Connected Accounts screen includes live provider checks once credentials are configured. Recovery allows manual retry of deliveries that have no record of submission. Broader Instagram niche trend metrics require an official source with the necessary access.

GitHub Actions passed for the initial integrated studio commit `a19d57d`, and Vercel served that revision of the prototype at the production alias. No billing changes, real media posts or platform consent actions have been performed. [GitHub Actions run](https://github.com/princeoji/creator-pilot-/actions/runs/47912622029)
