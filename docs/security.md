# Security and data handling

Creator Pilot is deployed as a private workspace for one operator. The password is stored as a scrypt hash. Browser login uses an HTTP-only SameSite session cookie and a random server-tracked session. HTTPS enables the Secure cookie flag. POST requests require JSON and a matching configured Origin. Login, API calls, voice preview, and provider requests have rate limits. OAuth redirects use expiring, one-time state. Google OAuth uses PKCE.

Google refresh tokens and Instagram long-lived access tokens are encrypted using the separately configured Fernet key. A Google disconnect deletes the stored token and attempts provider revocation. An Instagram disconnect removes the local token immediately. Revoke the provider grant under Instagram's app settings when needed. The integrations access only the scopes described in setup. Creator Pilot requests no direct-message or comment-management permission.

Media is served from private disk. An expiring signed URL becomes available only while Instagram is processing the associated job. The renderer accepts configured voice and music entries, API-selected Pexels files from allowed hosts, and authenticated Drive video through fixed Google endpoints. Provider media downloads are capped. Local files use a restricted FFmpeg demuxer and protocol list. Keep the base image and media libraries patched.

A delivery reserves the account and a content identity in SQLite. The hash is based on the original download for Drive videos and the output file for stock compositions. It catches byte-identical content. An altered or re-encoded clip can have a different hash. The app retains reservations for uncertain deliveries and records each confirmed platform ID before processing another platform. It does not retry a submission after an uncertain result.

To remove a clip, delete its media from Drafts. Published delivery records are retained for audit and deduplication. To erase the workspace, disconnect accounts, stop web and worker, and have the host operator delete the volume and any backups under their retention policy. Configure a real privacy policy and required provider deletion callbacks before opening registration to others. The public prototype stores its own drafts in the visitor's browser.

Avoid exposing the service without HTTPS. Be mindful of cached copies in backups. Avoid recording OAuth callback query strings, signed media URLs, or request bodies in proxy logs. Never commit the environment file, provider secrets, token key, models, or media.
