"""Render locally supplied licensed media; no network or paid API calls."""
import argparse
import pathlib
import subprocess
import tempfile
import shutil

def render(video, audio, output, captions=None):
    video, audio, output = map(lambda x: pathlib.Path(x).resolve(), (video,audio,output))
    if not video.is_file() or not audio.is_file():
        raise ValueError("Input files must exist")
    if output.suffix.lower() != ".mp4" or output.exists() or output in (video,audio):
        raise ValueError("Choose a new MP4 output path")
    with tempfile.TemporaryDirectory() as tmp:
        filters = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1"
        if captions:
            shutil.copyfile(pathlib.Path(captions).resolve(), pathlib.Path(tmp)/"captions.srt")
            filters += ",subtitles=captions.srt"
        subprocess.run(["ffmpeg","-nostdin","-n","-stream_loop","-1","-i",str(video),"-i",str(audio),"-map","0:v:0","-map","1:a:0","-vf",filters,"-r","30","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest","-t","60","-movflags","+faststart",str(output)],cwd=tmp,check=True,timeout=600)

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("video")
    p.add_argument("audio")
    p.add_argument("output")
    p.add_argument("--captions")
    a=p.parse_args()
    render(a.video,a.audio,a.output,a.captions)
