#!/bin/sh
# A made-up recording, with the Mac's own voice.
# Usage: sh examples/make-recording.sh FOLDER             10 seconds: screen, camera, voice
#        sh examples/make-recording.sh FOLDER complete    20 seconds, with a mouse, the sound of the computer, a phone film and B-roll
set -e
PATH="$PATH:/opt/homebrew/bin"
OUT="${1:?pass a folder}"
mkdir -p "$OUT"
FF="ffmpeg -nostdin -v error -y"

if [ "${2:-}" != complete ]; then
  say -o "$OUT/a.aiff" "Hello. Um. This is a test recording."
  say -o "$OUT/b.aiff" "The silence in the middle should be gone."
  $FF -i "$OUT/a.aiff" -i "$OUT/b.aiff" -filter_complex \
    "[0:a]aresample=48000,adelay=500:all=1[a];[1:a]aresample=48000,adelay=6000:all=1[b];[a][b]amix=inputs=2:duration=longest:normalize=0,apad[s]" \
    -map "[s]" -t 10 -ac 1 "$OUT/voice.wav"
  $FF -f lavfi -i testsrc2=size=1920x1080:rate=30 -t 10 -c:v libx264 -preset veryfast -pix_fmt yuv420p "$OUT/screen.mp4"
  $FF -f lavfi -i "gradients=size=1280x720:rate=30:c0=0x4b3f72:c1=0xd9a05b:speed=0.05" -i "$OUT/voice.wav" -t 10 \
    -c:v libx264 -preset veryfast -pix_fmt yuv420p -c:a aac "$OUT/camera.mp4"
  rm "$OUT/a.aiff" "$OUT/b.aiff"
  echo "wrote $OUT/screen.mp4, $OUT/camera.mp4 and $OUT/voice.wav"
  exit 0
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
uv run --quiet --project "$HERE/.." python "$HERE/draw.py" "$OUT"
H264="-c:v libx264 -preset veryfast -pix_fmt yuv420p"
if say -v '?' </dev/null | grep -q '^Samantha '; then VOICE="-v Samantha"; else VOICE=""; fi

# Each sentence starts at its own second, so the times in examples/edit.json fit.
INPUTS="" DELAYS="" NAMES="" N=0
speak() {
  say $VOICE -o "$OUT/say-$N.aiff" "$2"
  INPUTS="$INPUTS -i $OUT/say-$N.aiff"
  DELAYS="$DELAYS[$N:a]aresample=48000,adelay=$1:all=1[s$N];"
  NAMES="$NAMES[s$N]"
  N=$((N + 1))
}
speak 200 "I give Claude one instruction, and I get a whole edit."
speak 3350 "It cuts and it draws everything."
speak 5750 "Umm. I record my screen, my camera and my voice."
speak 9200 "Then Claude, no."
speak 10600 "Then Claude finds the words, cuts, and builds the timeline."
speak 14500 "Here I click, and this address stays private."
speak 17200 "The timeline is ready, and the next edit is better."
$FF $INPUTS -filter_complex "$DELAYS${NAMES}amix=inputs=$N:duration=longest:normalize=0,apad[out]" -map "[out]" -t 20 -ac 1 "$OUT/voice.wav"
say $VOICE -o "$OUT/say-phone.aiff" "This comes from my phone, on a walk."

# The screen: the page changes when the mouse clicks at second 15.2.
$FF -loop 1 -framerate 30 -t 15.2 -i "$OUT/page-1.png" -loop 1 -framerate 30 -t 4.8 -i "$OUT/page-2.png" \
  -filter_complex "[0:v][1:v]concat=n=2:v=1:a=0" $H264 "$OUT/screen.mp4"
# The camera: a drawn person who moves a little.
$FF -f lavfi -i "gradients=size=1280x720:rate=30:c0=0x2b2f45:c1=0x6d5a7e:speed=0.01" -loop 1 -framerate 30 -i "$OUT/person.png" \
  -filter_complex "[0:v][1:v]overlay=x=280+8*sin(t*1.3):y=10+6*sin(t*2.1)" -t 20 $H264 "$OUT/camera.mp4"
# The phone: upright, with noise in its voice.
$FF -f lavfi -i "gradients=size=1080x1920:rate=30:c0=0x35506b:c1=0xc98f6b:speed=0.02" -loop 1 -framerate 30 -i "$OUT/person.png" \
  -i "$OUT/say-phone.aiff" -f lavfi -i "anoisesrc=color=pink:amplitude=0.02:seed=7" \
  -filter_complex "[1:v]scale=1080:-2[p];[0:v][p]overlay=x=10*sin(t):y=840+8*sin(t*2)[v];[2:a]aresample=48000,adelay=400:all=1,apad[s];[s][3:a]amix=inputs=2:normalize=0[a]" \
  -map "[v]" -map "[a]" -t 3 $H264 -c:a aac "$OUT/phone.mp4"
# The computer makes a sound after the click.
$FF -f lavfi -i "sine=frequency=660:duration=0.8" -af "afade=t=out:d=0.8,adelay=15300:all=1,apad" -t 20 "$OUT/system.wav"
# The B-roll: a walk along a path.
$FF -loop 1 -framerate 30 -i "$OUT/walk.png" -vf "crop=1280:720:x=150*t:y=0" -t 4 $H264 "$OUT/walk.mp4"
rm "$OUT"/say-*.aiff "$OUT"/page-*.png "$OUT/person.png" "$OUT/walk.png"
echo "wrote screen.mp4, camera.mp4, voice.wav, system.wav, mouse.json, phone.mp4 and walk.mp4 in $OUT"
