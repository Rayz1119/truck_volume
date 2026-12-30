#!/usr/bin/env bash
# Install the runtime for the lidar volume service on Ubuntu 24.04 (aarch64).
# Usage (from the application directory):
#   sudo bash deploy_ubuntu2404.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "please run with sudo: sudo bash $0" >&2
  exit 1
fi

APP_DIR="${LIDAR_APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
echo "APP_DIR=$APP_DIR"
cd "$APP_DIR"

. /etc/os-release
if [ "${VERSION_ID:-}" != "24.04" ]; then
  echo "warning: this script targets Ubuntu 24.04, got ${VERSION_ID:-unknown}" >&2
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  ca-certificates curl gnupg lsb-release software-properties-common \
  python3-venv python3-pip python3-dev build-essential \
  libgl1 libglib2.0-0 libgomp1 libssl-dev

add-apt-repository -y universe >/dev/null 2>&1 || true

# ROS 2 Jazzy (Ubuntu 24.04)
install -m 0755 -d /usr/share/keyrings
curl -fsSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key \
  -o /usr/share/keyrings/ros-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu ${UBUNTU_CODENAME:-noble} main" \
  > /etc/apt/sources.list.d/ros2.list
apt-get update
apt-get install -y --no-install-recommends ros-jazzy-ros-base ros-jazzy-sensor-msgs-py

# Python virtual environment. --system-site-packages lets the venv see the
# system ROS2 Python packages (rclpy, sensor_msgs_py, ...).
python3 -m venv --system-site-packages "$APP_DIR/venv"
"$APP_DIR/venv/bin/python" -m pip install --upgrade pip wheel
"$APP_DIR/venv/bin/python" -m pip install -r "$APP_DIR/requirements-ubuntu2404.txt"

mkdir -p "$APP_DIR/data"

echo "--- import checks ---"
set +u
source /opt/ros/jazzy/setup.bash
set -u
"$APP_DIR/venv/bin/python" - <<'PY'
import numpy, scipy, cv2, open3d, pypcd4, grpc
import google.protobuf, pubsub, openpyxl, PIL, pandas, rclpy
from sensor_msgs_py import point_cloud2
print('imports ok: numpy=%s open3d=%s protobuf=%s' % (
    numpy.__version__, open3d.__version__, google.protobuf.__version__))
PY

PYTHONPATH="$APP_DIR/src:${PYTHONPATH:-}" "$APP_DIR/venv/bin/python" - <<'PY'
import volume_pb2, lidar_service_pb2, lidar_service_pb2_grpc
print('protobuf/grpc stubs ok')
PY

echo "done. Start with: bash $APP_DIR/start.sh"
