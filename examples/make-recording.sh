#!/bin/sh
# A made-up 10 second recording: a moving screen, a moving "camera", and the Mac's own voice.
# Usage: sh examples/make-recording.sh FOLDER
set -e
PATH="$PATH:/opt/homebrew/bin"
OUT="${1:?pass a folder}"
mkdir -p "$OUT"
say -o "$OUT/a.aiff" "Hello. Um. This is a test recording."
say -o "$OUT/b.aiff" "The silence in the middle should be gone."
ffmpeg -nostdin -v error -y -i "$OUT/a.aiff" -i "$OUT/b.aiff" -filter_complex \
  "[0:a]aresample=48000,adelay=500:all=1[a];[1:a]aresample=48000,adelay=6000:all=1[b];[a][b]amix=inputs=2:duration=longest:normalize=0,apad[s]" \
  -map "[s]" -t 10 -ac 1 "$OUT/voice.wav"
ffmpeg -nostdin -v error -y -f lavfi -i testsrc2=size=1920x1080:rate=30 -t 10 -c:v libx264 -preset veryfast -pix_fmt yuv420p "$OUT/screen.mp4"
ffmpeg -nostdin -v error -y -f lavfi -i "gradients=size=1280x720:rate=30:c0=0x4b3f72:c1=0xd9a05b:speed=0.05" -i "$OUT/voice.wav" -t 10 \
  -c:v libx264 -preset veryfast -pix_fmt yuv420p -c:a aac "$OUT/camera.mp4"
rm "$OUT/a.aiff" "$OUT/b.aiff"
echo "wrote $OUT/screen.mp4, $OUT/camera.mp4 and $OUT/voice.wav"
