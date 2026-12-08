# Installation

Use Python 3.12, FFmpeg with libass and the appropriate fonts, and a persistent filesystem. Docker Compose installs the runtime dependencies, including eSpeak NG and Hindi fonts. One web process and one worker share the same volume. Start with one operator account.

## Configure the workspace

Initialize a new host with `python3 deploy/studio-host.py init --origin https://your-studio.example`. Enter the workspace password directly in the terminal. The command creates a private `.env`, generates independent session and token-encryption keys, and leaves publishing disabled. Save the workspace password in your password manager.

For manual setup, copy `.env.example` to `.env` and restrict it to the service operator. Enter secrets via the host's secret configuration. For a Compose `.env` file, use single quotes around the password hash. Set `STUDIO_ORIGIN` to the exact browser origin, without a trailing slash. Use HTTPS outside localhost.

Generate and save each output privately. Choose a long, unique workspace password and save the original in your password manager.

```sh
python -c 'import getpass; from werkzeug.security import generate_password_hash; print(generate_password_hash(getpass.getpass("Workspace password: ")))'
python -c 'import secrets; print(secrets.token_urlsafe(48))'
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

The outputs correspond to `STUDIO_PASSWORD_HASH`, `STUDIO_SESSION_KEY` and `STUDIO_TOKEN_KEY`. Keep a secure backup of the token key with the database backup. The token key encrypts OAuth credentials and is required to restore connections.

## Install optional local models

Run `./deploy/install-models.sh` to install a pinned Piper English voice and a multilingual Whisper model into `models/`. The script verifies SHA-256 digests and preserves an existing voice catalog. Set `STUDIO_WHISPER_MODEL=/models/whisper-tiny` for Compose. For custom models, use the steps below.

- For Piper, place a model and its same-named `.onnx.json` file into `models/`. Add `models/voices.json` with entries such as `{"id":"en-lj","label":"English · LJ Speech","language":"en","license":"Public-domain training data","file":"en_US-ljspeech-medium.onnx"}` inside a JSON array.
- English LJ Speech is documented as using public-domain training data. The Hindi Pratham and Priyamvada model cards specify CC BY-NC-SA 4.0 for the training data. Review their terms before installing those models for a campaign or monetized account. The Docker image includes eSpeak NG English and Hindi variants as a basic offline option. [Piper voice model cards](https://huggingface.co/rhasspy/piper-voices/tree/main)
- Download a local faster-whisper model snapshot, for example Systran's multilingual tiny model, to `models/whisper-tiny`. Set `STUDIO_WHISPER_MODEL=/models/whisper-tiny`. The studio loads it from disk and supports word-timed subtitles. [faster-whisper tiny](https://huggingface.co/Systran/faster-whisper-tiny)
- For licensed music, place allowed audio files in `models/music/` and add a `catalog.json` array with `id`, `label`, `creator`, `license`, and `file` fields. Include only music whose terms cover your intended publication and keep the license evidence. No music is bundled.

## Enable APIs one at a time

| Integration | Configuration |
| --- | --- |
| Gemini or Groq | Set the provider key and model ID, then set `ENABLE_AI=true`. Configure each provider's daily request cap. |
| Pexels | Set `PEXELS_API_KEY` and `ENABLE_ASSETS=true`. |
| YouTube trends | Enable the YouTube Data API in Google Cloud. Set `YOUTUBE_API_KEY` and `ENABLE_TRENDS=true`. |
| Drive | Create a Google web OAuth client with redirect URI `<origin>/oauth/drive`, enable Drive API, and set `DRIVE_CLIENT_ID` and `DRIVE_CLIENT_SECRET`. |
| YouTube uploads | Use a separate Google web OAuth client with redirect URI `<origin>/oauth/youtube`, enable YouTube Data API, and set `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET`. |
| Instagram | Configure Instagram API with Instagram Login in the Meta app, register `<origin>/oauth/instagram`, set the Instagram app client ID and secret, and choose a supported Graph API version in `META_GRAPH_VERSION`. Use a Creator or Business account. Set the public privacy URL to `<origin>/privacy`, configure the data deletion callback at `<origin>/privacy/instagram-deletion`, and set `META_CALLBACK_SECRET` to the app secret that signs those callbacks. |

Connect provider accounts in **Connected accounts**. Add the required app test users and Meta roles before consent. Google Drive read-only folder automation requests the restricted full read-only Drive scope. An external app may require verification and possibly a security assessment. Google testing-mode refresh tokens can expire after seven days. Meta access for accounts outside app roles generally requires App Review and the appropriate access level. YouTube may limit uploads from unaudited API projects to private visibility. [Google Drive scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) · [Google OAuth web server flow](https://developers.google.com/identity/protocols/oauth2/web-server) · [YouTube upload audit](https://developers.google.com/youtube/v3/docs/videos/insert) · [Instagram publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)

## Local tests

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r worker/requirements.txt
python -m unittest discover -s worker -v
python -m compileall -q worker
node --check worker/studio_web/studio.js
```

Set `STUDIO_MEDIA_TEST=true`, `STUDIO_MODELS`, and `STUDIO_WHISPER_MODEL` to run the media smoke tests. FFmpeg and an existing English voice are required. Production credentials and remote uploads are optional for the local suite.
