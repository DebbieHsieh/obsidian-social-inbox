#!/bin/bash
# Local Apple Silicon audio/video transcription helper using ffmpeg + mlx-whisper.
# Uses a directory lock so only one transcription runs at a time (safe on 8GB RAM Macs).
#
# Usage:
#   1) Direct URL mode (Xiaohongshu):
#        transcribe.sh <noteId> <videoUrl>
#   2) Local media file mode (used by fetch_link.py):
#        transcribe.sh --file [--auto-lang] <id> <localPath>

set -euo pipefail
export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$SCRIPT_DIR/../.env"
if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

MODE="url"
AUTO_LANG="false"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --file)
      MODE="file"
      shift
      ;;
    --auto-lang)
      AUTO_LANG="true"
      shift
      ;;
    *)
      break
      ;;
  esac
done

ID="${1:-}"
SRC="${2:-}"

[[ "$ID" =~ ^[0-9A-Za-z_-]+$ ]] || { echo "Invalid ID format" >&2; exit 1; }

DIR="${WHISPER_TMP_DIR:-$HOME/.cache/obsidian-social-inbox-tmp}"
MODEL="${WHISPER_MODEL:-mlx-community/whisper-large-v3-turbo}"
DEFAULT_LANG="${WHISPER_DEFAULT_LANG:-zh}"
INITIAL_PROMPT="${WHISPER_INITIAL_PROMPT:-}"

mkdir -p "$DIR"
cd "$DIR"

# Serialize transcriptions to prevent OOM on 8GB Macs
LOCK="$DIR/.lock"
until mkdir "$LOCK" 2>/dev/null; do sleep 5; done
trap 'rm -rf "$LOCK" "$DIR/$ID.mp4" "$DIR/$ID.wav" "$DIR/$ID.txt"' EXIT

if [[ "$MODE" == "url" ]]; then
  [[ "$SRC" =~ ^https?://[A-Za-z0-9./_~%=\&?-]+$ ]] || { echo "Invalid video URL format" >&2; exit 1; }
  curl -sSL --max-time 300 \
    -A "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)" \
    -H "Referer: https://www.rednote.com/" \
    -o "$ID.mp4" "$SRC"
  INPUT_MEDIA="$ID.mp4"
else
  [[ -f "$SRC" ]] || { echo "Local media file not found" >&2; exit 1; }
  INPUT_MEDIA="$SRC"
fi

ffmpeg -y -loglevel error -i "$INPUT_MEDIA" -vn -ac 1 -ar 16000 "$ID.wav"

if [[ "$AUTO_LANG" == "true" ]]; then
  mlx_whisper "$ID.wav" \
    --model "$MODEL" \
    --output-format txt \
    --output-dir "$DIR" >/dev/null 2>&1
else
  CMD=(mlx_whisper "$ID.wav" --model "$MODEL" --language "$DEFAULT_LANG" --output-format txt --output-dir "$DIR")
  if [[ -n "$INITIAL_PROMPT" ]]; then
    CMD+=(--initial-prompt "$INITIAL_PROMPT")
  fi
  "${CMD[@]}" >/dev/null 2>&1
fi

cat "$DIR/$ID.txt"
