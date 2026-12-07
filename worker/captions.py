"""Generate SRT from local audio with faster-whisper (CPU)."""
import argparse
from faster_whisper import WhisperModel
def stamp(s):
    ms=max(0,round(s*1000))
    h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); sec,ms=divmod(ms,1000)
    return f"{h:02}:{m:02}:{sec:02},{ms:03}"
def captions(audio, output, model="tiny"):
    segments,_=WhisperModel(model,device="cpu",compute_type="int8").transcribe(audio)
    with open(output,"x",encoding="utf-8") as f:
        for i,s in enumerate(segments,1):
            f.write(f"{i}\n{stamp(s.start)} --> {stamp(s.end)}\n{s.text.strip()}\n\n")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("audio");p.add_argument("output");p.add_argument("--model",default="tiny");a=p.parse_args();captions(a.audio,a.output,a.model)
