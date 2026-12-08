"""Generate synchronized SRT cues from local audio with faster-whisper."""
import argparse
import string
import subprocess
from functools import lru_cache


def stamp(seconds):
    milliseconds = max(0, round(seconds * 1000))
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


@lru_cache(maxsize=1)
def load_model(model, local_only):
    from faster_whisper import WhisperModel
    return WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=2,
                        local_files_only=local_only)


def align_narration(entries, narration):
    """Reuse the spoken script when recognized words have a clear one-to-one match."""
    words = narration.split()
    if not words or len(words) != len(entries):
        return entries

    def normalized(word):
        return word.strip().strip(string.punctuation + "।॥…“”‘’").casefold()

    recognized = [normalized(text) for _, _, text in entries]
    expected = [normalized(word) for word in words]
    if not all(expected) or not all(recognized):
        return entries
    matches = sum(left == right for left, right in zip(recognized, expected))
    if matches * 4 < len(entries) * 3:
        return entries
    return [(start, end, word) for (start, end, _), word in zip(entries, words)]


def captions(audio, output, model="tiny", *, word_timed=False, language=None, local_only=False, narration=None):
    import numpy
    converted = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
         "-format_whitelist", "wav,mp3,mov,matroska,webm,flac,ogg", "-i", str(audio),
         "-vn", "-t", "60", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
        check=True, timeout=60, capture_output=True,
    )
    samples = numpy.frombuffer(converted.stdout, dtype="<i2").astype(numpy.float32) / 32768.0
    if not samples.size:
        return 0
    segments, _ = load_model(model, local_only).transcribe(
        samples, language=language, word_timestamps=word_timed, beam_size=1
    )
    entries = []
    for segment in segments:
        words = [(word.start, word.end, word.word) for word in segment.words or []] if word_timed else []
        entries.extend(words or [(segment.start, segment.end, segment.text)])
    if narration and word_timed:
        entries = align_narration(entries, narration)
    index = 0
    with open(output, "x", encoding="utf-8") as file:
        for start, end, text in entries:
            text = text.strip().replace("<", "‹").replace(">", "›").replace("{", "(").replace("}", ")")
            if text and end > start:
                index += 1
                file.write(f"{index}\n{stamp(start)} --> {stamp(end)}\n{text}\n\n")
    return index


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("audio")
    parser.add_argument("output")
    parser.add_argument("--model", default="tiny")
    parser.add_argument("--words", action="store_true")
    args = parser.parse_args()
    captions(args.audio, args.output, args.model, word_timed=args.words)
