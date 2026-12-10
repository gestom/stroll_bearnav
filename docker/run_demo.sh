#!/bin/bash
# Headless BearNav teach-and-repeat demo (see Dockerfile header).
set -u
source /opt/ros/kinetic/setup.bash
source /ws/devel/setup.bash
PORT=${ROS_MASTER_PORT:-11442}
export ROS_MASTER_URI=http://localhost:${PORT}
export ROS_HOSTNAME=localhost
export PYTHONUNBUFFERED=1
LOOPS=${LOOPS:-4}
OFFSET_Y=${OFFSET_Y:-1.0}
OFFSET_YAW=${OFFSET_YAW:-10}
BASELINE=${BASELINE:-1}
BASELINE_LOOPS=${BASELINE_LOOPS:-2}
OUT=${OUT:-/tmp/bearnav_out}
D=/ws/src/stroll_bearnav/docker
mkdir -p "$OUT/maps" "$OUT/logs"
export ROS_LOG_DIR=$OUT/logs

roscore -p "$PORT" > "$OUT/logs/roscore.txt" 2>&1 &
CORE=$!
for i in $(seq 1 50); do rostopic list >/dev/null 2>&1 && break; sleep 0.2; done

stop_launch() { kill -INT "$1" 2>/dev/null; for i in $(seq 1 50); do kill -0 "$1" 2>/dev/null || return 0; sleep 0.2; done; kill -9 "$1" 2>/dev/null; }

echo "[demo] === TEACH: driving a closed loop with the joystick, mapper_node records the map ==="
roslaunch "$D/teach.launch" folder:="$OUT/maps" > "$OUT/logs/teach_launch.txt" 2>&1 &
L=$!
python "$D/demo_driver.py" teach loop "$OUT/teach.csv"
stop_launch $L
NMAPS=$(ls "$OUT/maps"/loop_*.yaml 2>/dev/null | wc -l)
echo "[demo] teach: $NMAPS local maps + path profile saved in $OUT/maps"
[ "$NMAPS" -gt 10 ] || { echo "[demo] RESULT: FAIL (mapping produced no maps)"; kill $CORE; exit 1; }

TH0=$(python -c "import math;print(math.radians($OFFSET_YAW))")
Y0=$(python -c "print(-3.5+$OFFSET_Y)")
echo "[demo] === REPEAT: start offset ${OFFSET_Y} m lateral, ${OFFSET_YAW} deg heading; actuator angular gain +3%, bias 0.01 rad/s; $LOOPS traversals ==="
roslaunch "$D/repeat.launch" folder:="$OUT/maps" y0:="$Y0" th0:="$TH0" > "$OUT/logs/repeat_launch.txt" 2>&1 &
L=$!
python "$D/demo_driver.py" repeat loop "$OUT/repeat.csv" "$LOOPS"
stop_launch $L

BCSV=-
if [ "$BASELINE" = "1" ]; then
  echo "[demo] === BASELINE: same start, pixelTurnGain=0 (velocity profile replay only), $BASELINE_LOOPS traversals ==="
  roslaunch "$D/repeat.launch" folder:="$OUT/maps" y0:="$Y0" th0:="$TH0" > "$OUT/logs/baseline_launch.txt" 2>&1 &
  L=$!
  python "$D/demo_driver.py" repeat loop "$OUT/baseline.csv" "$BASELINE_LOOPS" 0.0
  stop_launch $L
  BCSV=$OUT/baseline.csv
fi
kill -INT $CORE; wait $CORE 2>/dev/null

echo "[demo] === EVALUATION (ground truth) ==="
python "$D/evaluate.py" "$OUT/teach.csv" "$OUT/repeat.csv" "$BCSV" "$OUT/trajectories.png"
RC=$?
if [ $RC -eq 0 ]; then echo "[demo] RESULT: PASS"; else echo "[demo] RESULT: FAIL"; fi
exit $RC
