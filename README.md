# Creator Pilot
Independent content automation project. Initial milestone: local dashboard, manual draft creation and approval. Open index.html in a browser. Drafts are stored locally; no backend or live publishing yet.

## Roadmap
- Server-side authentication, database, durable job queue and scheduler.
- Trend discovery via permitted data sources; Gemini/Groq script generation with quota-aware fallback.
- Licensed Pexels assets and Google Drive ingestion; Piper, Whisper and FFmpeg rendering worker.
- Preview, approval, rejection, ten consecutive approvals before optional autopilot; explicit opt-in and stop control.
- OAuth and official YouTube/Instagram publishing APIs, retries with idempotency and post history.
- Cloud deployment, cost caps (no paid calls by default), monitoring and tests.

Never commit credentials. API quotas, app review and cloud compute availability must be verified. This is not a clone of private Katran code.
