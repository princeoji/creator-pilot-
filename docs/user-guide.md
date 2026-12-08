# Using Creator Pilot

## Create and review

1. Sign in with the workspace password and set a niche and an optional writing style under **Settings & autopilot**.
2. In **Discover trends**, select a country and optionally add YouTube channel IDs. Regional results come from YouTube's popular-video chart. Channel comparisons show views relative to the median of other sampled uploads. Channel ages and windows differ, so use the score as a topic signal. **Suggest ideas with AI** creates separately labeled topic ideas.
3. Choose **Use topic** or enter one in **Video studio**. Generate a script and metadata, try ten opening hooks, or write the narration yourself. Edit the script, caption, hashtags, and stock search phrases before queuing.
4. Select the narration language, voice, speed, captions, and optionally a configured licensed soundtrack. Play a voice sample and queue the render.
5. In **Drafts**, refresh until the video is ready. Preview or download it and inspect stock credits. Approve it to schedule, or reject it. Rejection resets the ten-approval streak and disables autopilot.
6. For Google Drive, open **Connected accounts** and authorize Drive. Browse a folder under **Google Drive**, select a clip, set a trim and captions, and import it. Metadata generation uses the clip title and niche. Previously imported Drive IDs are shown as used.

## Publish

Connect the intended YouTube channel and Instagram professional account. After the operator enables publishing, open an approved draft and select destinations. Choose **Publish now** to queue immediate delivery or choose a date and time in the workspace timezone. Check **Content calendar** or **Publishing history** for status. An Instagram permalink can take time to appear after a successful publish.

In **Settings & autopilot**, set posting times, a daily limit, and destinations. After ten consecutive manual approvals, opt in to autopilot. At a posting time it schedules the next ready video. **Pause now** prevents new automatic work and publishing calls. A network request already accepted by a platform can still complete. Turn off autopilot or reject a draft to return to manual approval. The suggested starting times are generic.

Drive folder ingestion and automatic stock drafting are independent settings. In manual mode their outputs go into Drafts. With autopilot active, ready drafts can be scheduled at the opted-in times. Review media, credits, and captions before enabling unattended posting.

Use **Integration checks** under **Connected accounts** to confirm provider setup. The checks use a fixed script prompt, a stock query, a trend query, or a read-only account request. They use provider quota. The result includes the time of the last successful check.

To accept access requests, enable `STUDIO_ENABLE_ACCESS_REQUESTS` and share `/signup`. Review or remove requests under **Settings → Access requests**. Access requests do not create a workspace login or send an email.

For generated narration, the studio uses the original script text when Whisper’s word timing closely matches it. Drive clips use the detected speech.

Use **Scene to browse** to select an exact Pexels clip for an individual scene. Unselected scenes use automatic matching. **Approve for next posting time** uses the configured workspace timezone, default publishing destinations and daily limit. The calendar opens on the scheduled day.

**Discover trends** separates YouTube results, AI suggestions and signals from your connected Instagram account. Instagram comparisons use recorded likes and comments on your own recent Reels and omit ratios when there are too few visible results. **Suggest a writing style from examples** sends only the examples you enter to the configured AI provider. Review the result and save Settings to use it in future scripts.
