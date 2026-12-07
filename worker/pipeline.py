"""Local pipeline using installed Piper and FFmpeg; no paid services."""
import argparse, pathlib, subprocess, tempfile
from render import render

def run(script, model, video, output, captions=None):
    script = pathlib.Path(script).read_text(encoding="utf-8").strip()
    if not script or len(script)>5000:
        raise ValueError("Provide a script of 1–5000 characters")
    with tempfile.TemporaryDirectory() as tmp:
        audio = pathlib.Path(tmp)/"voice.wav"
        subprocess.run(["piper","--model",str(pathlib.Path(model).resolve()),"--output_file",str(audio)],input=script,text=True,check=True,timeout=180)
        render(video,audio,output,captions)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("script","model","video","output"): p.add_argument(name)
    p.add_argument("--captions")
    a=p.parse_args()
    run(a.script,a.model,a.video,a.output,a.captions)
