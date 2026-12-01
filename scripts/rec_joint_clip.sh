#!/usr/bin/env bash
# rec_joint_clip.sh — Rekam 1 klip sinkron: ToF/Kinect (ros2 bag MCAP) + 2x ESP32 CSI (CSV)
# Penggunaan:
#   ./rec_joint_clip.sh <CLIP_ID> <ACT_SEC> [PRE_SEC=5] [POST_SEC=10]
# Contoh:
#   ./rec_joint_clip.sh P1S1_REF 0 0 60      # Baseline B0 / REF kosong 60 dtk
#   ./rec_joint_clip.sh P1_R1_N4 1 5 10      # Jatuh depan cepat (PRE 5s, ACT 1s, POST 10s = 16s)
#   ./rec_joint_clip.sh P1_R1_N5 3 5 10      # Jatuh depan pelan (PRE 5s, ACT 3s, POST 10s = 18s)
set -euo pipefail

NAME="${1:?Masukkan CLIP_ID, misal: P1_R1_N4 atau P1S1_REF}"
ACT="${2:?Masukkan durasi aksi (detik), misal: 1 atau 3 (0 untuk REF/B0)}"
PRE="${3:-5}"
POST="${4:-10}"

DATA_DIR="${DATA_DIR:-$HOME/FallPrevent/Data}"
CSI_SCRIPT="${CSI_SCRIPT:-$HOME/csi_ws/scripts/csi_record.py}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
RX1_PORT="${RX1_PORT:-/dev/csi_rx1}"
RX2_PORT="${RX2_PORT:-/dev/csi_rx2}"
REC_ROS="${REC_ROS:-1}"
ROS_TOPICS="${ROS_TOPICS:-/depth_frame /point_cloud}"

mkdir -p "$DATA_DIR/bags" "$DATA_DIR/csi"
BAG="$DATA_DIR/bags/$NAME"
CSI_PREFIX="$DATA_DIR/csi/$NAME"
CUE_LOG="$DATA_DIR/cue_log.csv"
ROS_LOG="$DATA_DIR/last_ros_rec.log"

if [ -e "$BAG" ] || [ -e "${CSI_PREFIX}_rx1.csv" ]; then
  echo "GAGAL: Klip $NAME sudah ada di $DATA_DIR (ganti nama ke _x1 dulu jika mengulang)."
  exit 1
fi

TOTAL=$((PRE + ACT + POST))
SAFETY=$((TOTAL + 20))
RECPID=""

cleanup() {
  if [ -n "$RECPID" ] && kill -0 "$RECPID" 2>/dev/null; then
    kill -INT "$RECPID" 2>/dev/null || true
    wait "$RECPID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if [ "$REC_ROS" = "1" ]; then
  set +u; source /opt/ros/jazzy/setup.bash 2>/dev/null || true; set -u
  echo "[1/2] Menyalakan ros2 bag record ($ROS_TOPICS) -> $BAG ..."
  timeout -s INT "$SAFETY" ros2 bag record -s mcap -o "$BAG" --topics $ROS_TOPICS >"$ROS_LOG" 2>&1 &
  RECPID=$!
  # Tunggu sampai file .mcap terbentuk dan mulai terisi
  ready=0
  for _ in $(seq 1 80); do
    kill -0 "$RECPID" 2>/dev/null || { echo "GAGAL: ros2 bag record berhenti. Cek $ROS_LOG"; exit 2; }
    sz=$(stat -c %s "$BAG"/*.mcap 2>/dev/null | head -1 || echo 0)
    if [ "${sz:-0}" -gt 50000 ]; then ready=1; break; fi
    sleep 0.1
  done
  if [ "$ready" != 1 ]; then
    echo "GAGAL: ros2 bag record belum menulis data setelah 8 dtk. Cek $ROS_LOG"
    exit 2
  fi
  echo "[OK] ROS 2 bag siap merekam."
fi

echo "[2/2] Menjalankan csi_record.py (RX1=$RX1_PORT, RX2=$RX2_PORT) -> ${CSI_PREFIX}_rx*.csv ..."
if [ "$ACT" = "0" ]; then
  "$PYTHON_BIN" "$CSI_SCRIPT" -p "rx1=$RX1_PORT" -p "rx2=$RX2_PORT" -d "$POST" -o "$CSI_PREFIX"
else
  "$PYTHON_BIN" "$CSI_SCRIPT" -p "rx1=$RX1_PORT" -p "rx2=$RX2_PORT" \
    --act "$ACT" --pre "$PRE" --post "$POST" --cue-log "$CUE_LOG" --clip-id "$NAME" -o "$CSI_PREFIX"
fi

cleanup
echo "=== SELESAI KLIP $NAME (Total ${TOTAL} dtk) ==="
