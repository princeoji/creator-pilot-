# Local setup
This is a development prototype, not a deployed service.
Server-side environment variables: APP_ACCESS_TOKEN, ENABLE_AI, GEMINI_API_KEY, GEMINI_MODEL, GROQ_API_KEY, GROQ_MODEL, ENABLE_ASSETS, PEXELS_API_KEY. Enable providers only after verifying free quota and billing controls. Never expose tokens in public frontend code.
For local video rendering install Python, FFmpeg with subtitle support, Piper and a licensed voice model. Run from worker: python pipeline.py script.txt voice.onnx licensed-video.mp4 output.mp4 --captions captions.srt
Caption files must currently be supplied manually. Provider endpoints and rendering require integration tests. Publishing, durable scheduling, Google Drive OAuth and cloud rendering remain unfinished. Do not enable paid billing automatically.
