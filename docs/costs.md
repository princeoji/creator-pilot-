# Costs and quotas

Target operating cost is ₹0 per month. No billing changes are required to run the code locally. Free provider quotas are account-specific and can change.

| Component | Cost and quota controls |
| --- | --- |
| Gemini | The official rate and pricing documentation was checked for Gemini 2.5 Flash-Lite. Choose a currently supported model available to your project. The default daily cap is ten attempted requests. [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) |
| Groq | The official models list includes `llama-3.1-8b-instant`. Confirm Free Plan limits in your provider account. The fallback has a separate ten-attempt daily cap. [Models](https://console.groq.com/docs/models) · [Rate limits](https://console.groq.com/docs/rate-limits) |
| YouTube | Trend requests use chart, channels, playlistItems, and videos endpoints. The studio caps manual trend requests to 20 per UTC day. Uploads are subject to the project's API quota and audit restrictions. [YouTube quota costs](https://developers.google.com/youtube/v3/determine_quota_cost) |
| Pexels | App search is limited to 20 calls per UTC day. Each stock scene uses a separate worker search. Review the Pexels API terms, attribution, and license before publication. [Pexels API](https://www.pexels.com/api/) · [License](https://www.pexels.com/license/) |
| Rendering | FFmpeg, local Piper or eSpeak, and local faster-whisper avoid per-render inference fees. The worker processes one job at a time, targets up to 60 seconds per clip, caps Drive downloads at 200 MiB and resulting media at 100 MiB, and checks free disk space before rendering. |
| Hosting | An existing always-on Linux host with persistent disk avoids a new subscription. Oracle Cloud describes Always Free compute and storage allocations, subject to region capacity, account eligibility, available shape, and current terms. Confirm those in the account before provisioning. [Oracle Cloud Free Tier](https://www.oracle.com/cloud/free/) |
| Vercel | The Vercel deployment serves the static prototype and short-lived API handlers. It does not supply this project's persistent worker and storage. Check current plan eligibility and usage restrictions before using it for commercial activity. [Vercel fair use](https://vercel.com/docs/limits/fair-use-guidelines) |

Free-tier use can stop when quotas, hosting capacity, app-review requirements, or eligibility limits are reached. Keep publishing disabled until authorized accounts and approved quota limits are configured.
