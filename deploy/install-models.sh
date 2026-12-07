#!/usr/bin/env bash
set -euo pipefail

model_root=${1:-models}
voice_base=https://huggingface.co/rhasspy/piper-voices/resolve/7e394cbe8861b97c4b4bccbae60f2ce57dcd916f/en/en_US/ljspeech/medium
whisper_base=https://huggingface.co/Systran/faster-whisper-tiny/resolve/d90ca5fe260221311c53c58e660288d3deb8d356
mkdir -p "$model_root/whisper-tiny"

temporary=""
trap 'if [[ -n "$temporary" ]]; then rm -f -- "$temporary"; fi' EXIT

verify() {
  printf '%s  %s\n' "$1" "$2" | sha256sum --check --status
}

download() {
  local url=$1 relative_path=$2 checksum=$3
  local target="$model_root/$relative_path"
  if [[ -f "$target" ]]; then
    if verify "$checksum" "$target"; then
      return
    fi
    printf 'Checksum mismatch for existing model file: %s\n' "$target" >&2
    return 1
  fi
  temporary=$(mktemp -- "$target.XXXXXX")
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --connect-timeout 15 --max-time 240 --retry 2 --output "$temporary" "$url"
  if ! verify "$checksum" "$temporary"; then
    printf 'Checksum mismatch for downloaded model file: %s\n' "$target" >&2
    return 1
  fi
  chmod 0644 "$temporary"
  mv -- "$temporary" "$target"
  temporary=""
}

download "$voice_base/en_US-ljspeech-medium.onnx" en_US-ljspeech-medium.onnx \
  6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22
download "$voice_base/en_US-ljspeech-medium.onnx.json" en_US-ljspeech-medium.onnx.json \
  141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860
download "$whisper_base/config.json" whisper-tiny/config.json \
  a73a28cdfe1c43ccc7202fa333d1f89c202477271407ae9a7f19afa52039cac8
download "$whisper_base/model.bin" whisper-tiny/model.bin \
  dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1
download "$whisper_base/tokenizer.json" whisper-tiny/tokenizer.json \
  fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab
download "$whisper_base/vocabulary.txt" whisper-tiny/vocabulary.txt \
  34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913

if [[ ! -e "$model_root/voices.json" ]]; then
  cat > "$model_root/voices.json" <<'JSON'
[
  {
    "id": "en-lj",
    "label": "English · LJ Speech",
    "language": "en",
    "license": "Public-domain training data",
    "file": "en_US-ljspeech-medium.onnx"
  }
]
JSON
fi
printf 'Installed and verified Piper and Whisper models in %s\n' "$model_root"
