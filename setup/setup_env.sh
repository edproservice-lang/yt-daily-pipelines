#!/usr/bin/env bash
set -euo pipefail

CHANNEL="${1:-}"
if [ -z "$CHANNEL" ]; then
  echo "Usage: $0 CHANNEL (curiouscanine|desfecho)" >&2
  exit 1
fi

REPO="$(git rev-parse --show-toplevel)"

sudo mkdir -p /workspace /home/box /workspace/youtube-novelinha /workspace/ped-grokbot
sudo chown -R "$USER" /workspace /home/box

umask 077
mkdir -p /home/box/.secrets/images
if [ "$HOME" != "/home/box" ]; then
  ln -sfn /home/box/.secrets "$HOME/.secrets"
fi

if [ -n "${YT_TOKEN_DESFECHO:-}" ]; then
  printf '%s' "$YT_TOKEN_DESFECHO" > /home/box/.secrets/desfecho-youtube-token.json
  echo "desfecho-youtube-token.json"
fi

if [ -n "${YT_TOKEN_CURIOUSCANINE:-}" ]; then
  printf '%s' "$YT_TOKEN_CURIOUSCANINE" > /home/box/.secrets/curiouscanine-youtube-token.json
  echo "curiouscanine-youtube-token.json"
fi

if [ -n "${GEMINI_API_KEY_TVRECEITAS:-}" ]; then
  printf '%s' "$GEMINI_API_KEY_TVRECEITAS" > /home/box/.secrets/gemini_clave_vision_key_alt
  echo "gemini_clave_vision_key_alt"
fi

if [ -n "${GEMINI_API_KEY_CURIOUSCANINE:-}" ]; then
  printf '%s' "$GEMINI_API_KEY_CURIOUSCANINE" > /home/box/.secrets/gemini_clave_vision_key
  echo "gemini_clave_vision_key"
fi

if [ -n "${PIXABAY_API_KEY:-}" ]; then
  printf '%s' "$PIXABAY_API_KEY" > /home/box/.secrets/pixabay_api_key
  echo "pixabay_api_key"
fi

if [ -n "${UNSPLASH_KEY_FILE:-}" ]; then
  printf '%s' "$UNSPLASH_KEY_FILE" > /home/box/.secrets/images/unsplash.txt
  echo "unsplash.txt"
fi

ln -sfn "$REPO/music-library" /workspace/music-library
ln -sfn "$REPO/ped-music" /workspace/ped-grokbot/music
ln -sfn "$REPO/curiouscanine" /workspace/curiouscanine
ln -sfn "$REPO/desfecho/pipeline" /workspace/youtube-novelinha/pipeline

mkdir -p "$REPO/work/desfecho"
ln -sfn "$REPO/work/desfecho" /workspace/youtube-novelinha/episodes

PY="$(command -v python3)"

for venv_python in \
  "/workspace/youtube-novelinha/sdenv/venv/bin/python" \
  "/workspace/youtube-novelinha/oauthenv/bin/python" \
  "/workspace/youtube-novelinha/test-video/.venv/bin/python"; do
  dir_path="$(dirname "$venv_python")"
  mkdir -p "$dir_path"
  cat <<EOF > "$venv_python"
#!/usr/bin/env bash
exec "$PY" "\$@"
EOF
  chmod +x "$venv_python"
done

if [ "$CHANNEL" = "desfecho" ]; then
  mkdir -p /workspace/youtube-novelinha/sdenv/models
  ln -sfn "$HOME/models/realvisxl4l" /workspace/youtube-novelinha/sdenv/models/realvisxl4l
fi

sudo mkdir -p /usr/share/fonts/truetype/sand-box/google/Anton
sudo cp "$REPO/fonts/Anton-Regular.ttf" /usr/share/fonts/truetype/sand-box/google/Anton/
sudo fc-cache -f >/dev/null || true

if [ -n "${MUSIC_KEY:-}" ]; then
  python3 "$REPO/common/music_crypt.py" decrypt "$REPO/music-enc/$CHANNEL" "$REPO/music-library/$CHANNEL" || true
else
  echo "WARNING: MUSIC_KEY not set. Pipelines will fall back to CC0 tracks."
fi

echo "setup ok for $CHANNEL"
