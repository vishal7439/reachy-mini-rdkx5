#!/bin/bash
# Stage 3 benchmark for the Reachy Mini ROS 2 layer. Run as root from the ros2 folder: ./benchmark.sh
#   Idle    : 5 s of CPU, BPU and temperature with only the robot's services running (nothing moves)
#   Part 1  : YOLOv8n alone on the BPU with D-Robotics' hrt_model_exec (nothing moves)
#   Part 2  : camera + YOLOv8n + head tracking for 30 s (the head follows you)
#   Part 3  : the same while you talk to the robot, so both workloads run together
# It only reads measurements and changes no settings. Results: bench/<date-time>/results.md
# Stop at any time with Ctrl+C; the app's red EMERGENCY STOP button always works.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLS="$HERE/tools/bench_tools.py"
SECS="${BENCH_SECONDS:-30}"
OUT="$HERE/bench/$(date +%Y%m%d-%H%M)"
LOG=/tmp/reachy_bench_launch.log

if pgrep -f "reachy_tracking.launch.py" >/dev/null; then
  echo "Tracking is already running. Run ./stop_tracking.sh first, then start this again."
  exit 1
fi
mkdir -p "$OUT"
set +u; source /opt/tros/humble/setup.bash; set -u

finish() {
  "$HERE/stop_tracking.sh" >/dev/null 2>&1
  chown -R sunrise:sunrise "$HERE/bench" 2>/dev/null
}
trap 'echo; echo "Stopped. Tracking is off; press Centre or Sleep in the app."; finish; exit 130' INT

echo "== Idle: 5 seconds, nothing moves =="
python3 "$TOOLS" collect --seconds 5 --label "Idle" --out "$OUT/idle.json"

echo
echo "== Part 1: YOLOv8n alone on the BPU, nothing moves =="
CFG_DIR="$HERE/run/config"
CFG=$(ls "$CFG_DIR" 2>/dev/null | grep -iE '^yolov8.*workconfig.*\.json$' | grep -viE "seg|pose|obb|cls" | head -n 1)
MODEL=$(python3 "$TOOLS" model --config "$CFG_DIR/$CFG" --run-dir "$HERE/run")
echo "$MODEL" > "$OUT/model_file.txt"
if [ -z "$MODEL" ]; then
  echo "  Could not find the YOLOv8 .bin file, so part 1 is skipped."
elif ! command -v hrt_model_exec >/dev/null; then
  echo "  hrt_model_exec is not installed, so part 1 is skipped."
else
  echo "  Model: $MODEL"
  hrt_model_exec model_info --model_file "$MODEL" > "$OUT/model_info.txt" 2>&1
  hrt_model_exec perf --model_file "$MODEL" --thread_num 1 --frame_count 200 > "$OUT/perf_1thread.txt" 2>&1
  hrt_model_exec perf --model_file "$MODEL" --thread_num 2 --frame_count 200 > "$OUT/perf_2threads.txt" 2>&1
  grep -hE "Average +latency|Frame +rate" "$OUT/perf_1thread.txt" | sed 's/^ */  1 thread : /'
  grep -hE "Average +latency|Frame +rate" "$OUT/perf_2threads.txt" | sed 's/^ */  2 threads: /'
fi

echo
echo "== Part 2: camera + YOLOv8n + head tracking, ${SECS} s. THE HEAD WILL MOVE. =="
echo "  1. In the app, press Wake up and wait until the head is still."
echo "  2. Keep one hand on the 5 V servo plug."
echo "  3. Stand 1-2 m in front of the camera and move around a little during the test."
read -r -p "  Press Enter when ready... " _
nohup "$HERE/start_tracking.sh" > "$LOG" 2>&1 < /dev/null &
echo "  Starting the pipeline (20 s)..."
sleep 20
if ! pgrep -f "/dnn_node_example/example" >/dev/null; then
  echo "  The YOLO node did not start. Last lines of $LOG:"; tail -n 15 "$LOG"; finish; exit 1
fi
command -v hrut_somstatus >/dev/null && timeout 3 hrut_somstatus > "$OUT/hrut_somstatus.txt" 2>&1
python3 "$TOOLS" collect --seconds "$SECS" --label "Part 2" --out "$OUT/part2.json" --proof

echo
echo "== Part 3: the same while you talk to the robot, ${SECS} s =="
echo "  Start a conversation (the app's talk button, or \"Hey Reachy\") and keep talking for the whole test."
read -r -p "  Press Enter as soon as the robot starts answering... " _
python3 "$TOOLS" collect --seconds "$SECS" --label "Part 3" --out "$OUT/part3.json"

echo
echo "== Stopping the pipeline =="
finish
echo "  Done. Tracking is off; press Centre or Sleep in the app."
echo
python3 "$TOOLS" report --dir "$OUT"
chown -R sunrise:sunrise "$HERE/bench" 2>/dev/null
echo "Saved: $OUT/results.md"
