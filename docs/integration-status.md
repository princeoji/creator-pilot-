# Integration status

Refer to [PROGRESS.md](../PROGRESS.md) for milestones and evidence. The public reference describes niche ideas, original reels in a chosen style, 9:16 word-timed captions, a ten-hook tool, a queue, approve/reject, post-now and scheduled posting, two destinations, recent posts, token disconnect, a ten-approval opt-in, and a pause switch. Creator Pilot uses separate branding, its own interface, and an always-on worker instead of depending on a creator's laptop. [Public Katran site](https://katran.solodac.com/?src=ig-dm) · [Katran hooks](https://katran.solodac.com/hooks)

| Capability | Studio behavior and limits |
| --- | --- |
| Niche discovery and outlier views | Uses public YouTube Data API results and optional per-channel comparisons. Connected Instagram accounts can compare recent Reel likes and comments against their own median. Instagram-wide niche rankings and competitor view multiples are unavailable with the selected account API. |
| Original scripts and hooks | Structured Gemini and Groq requests, provider labels and bounded fallbacks. Live API keys required to verify. |
| Visual creation | Assembles operator-selected or automatically matched licensed stock clips and imports and trims Drive clips. There is no generative video model. |
| Voice and captions | Adjustable local voices and word-timed SRT, with selectable burned-in styling. Some voices require installation or have license restrictions. |
| Review and scheduling | Secure workspace dashboard, preview and approval, publish-now, approval for the next configured time, a timezone-aware monthly calendar and recurring opt-in rules. |
| Posted history | Per-platform outcomes, returned IDs, optional links and recent connected-account statistics. Live API verification is pending. |
| Account onboarding | A private operator workspace and OAuth connection screens. The optional public waitlist accepts access requests for operator review. Self-service workspaces and automated invitation email remain unimplemented. The signed Instagram deletion callback and a confirmation URL are implemented and tested with a locally signed fixture. |
| Style matching | Voice, language, caption styles, soundtrack, topic, shots and metadata are configurable. The operator can request writing-style suggestions from examples they supply and review the suggestion before saving it. |
| Reliability | Single-host durable disk and database, network-failure review, per-platform duplicate guards, and encryption. Optional private S3-compatible artifact storage is implemented. Horizontal scaling and live object-store verification remain outstanding. |
