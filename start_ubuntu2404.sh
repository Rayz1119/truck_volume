#!/usr/bin/env bash
# Start the lidar volume service on Ubuntu 24.04 / ROS2 Jazzy.
set -e

APP_DIR="${LIDAR_APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
cd "$APP_DIR"

set +u
source /opt/ros/jazzy/setup.bash
source "$APP_DIR/venv/bin/activate"
set -u

# Vendor camera SDK libraries (aarch64)
export LD_LIBRARY_PATH="$APP_DIR/src/dhnetsdk/lib:$APP_DIR/src/tcpsdk/lib/unix:${LD_LIBRARY_PATH:-}"
export PYTHONPATH="$APP_DIR/src:${PYTHONPATH:-}"
export PYTHONUNBUFFERED=1

mkdir -p "$APP_DIR/data"
exec python3 "$APP_DIR/src/main.py"
