#!/usr/bin/env bash
# NanoPC-T6 Plus (RK3588) board info + deployment check.
# Usage:  bash board_info.sh | tee board_info.txt
set -u

line() { printf '\n===== %s =====\n' "$1"; }

line "Board / OS"
if [ -r /proc/device-tree/model ]; then
  echo "Model: $(tr -d '\0' < /proc/device-tree/model)"
fi
if [ -r /proc/device-tree/compatible ]; then
  echo "Compatible: $(tr -d '\0' < /proc/device-tree/compatible)"
fi
echo "Hostname: $(hostname)"
echo "Kernel: $(uname -a)"
echo "Arch: $(uname -m)"
[ -r /etc/os-release ] && grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release

line "CPU"
lscpu 2>/dev/null | grep -E 'Architecture|Model name|CPU\(s\)|Thread|Core|MHz' || true
echo "nproc: $(nproc)"
for f in /sys/devices/system/cpu/cpufreq/policy0/cpuinfo_max_freq \
         /sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq; do
  [ -r "$f" ] && echo "$(basename "$f"): $(cat "$f")"
done

line "Memory"
free -h
[ -r /proc/meminfo ] && grep -E '^(MemTotal|MemAvailable|SwapTotal):' /proc/meminfo

line "Storage"
lsblk -o NAME,SIZE,TYPE,MOUNTPOINT 2>/dev/null || df -h
df -h / /home 2>/dev/null

line "Network"
ip -br a 2>/dev/null || ifconfig

line "Temperature"
for z in /sys/class/thermal/thermal_zone*; do
  [ -r "$z/type" ] || continue
  t=$(cat "$z/temp" 2>/dev/null || true)
  echo "$z  $(cat "$z/type")  ${t} mC"
done

line "NPU"
if [ -e /sys/kernel/debug/rknpu ]; then
  echo "rknpu version: $(sudo -n cat /sys/kernel/debug/rknpu/version 2>/dev/null || cat /sys/kernel/debug/rknpu/version 2>/dev/null || echo 'need root')"
  echo "rknpu load: $(sudo -n cat /sys/kernel/debug/rknpu/load 2>/dev/null || cat /sys/kernel/debug/rknpu/load 2>/dev/null || echo 'need root')"
else
  echo "no /sys/kernel/debug/rknpu"
fi
[ -r /sys/class/devfreq/fdab0000.npu/cur_freq ] && echo "npu cur_freq: $(cat /sys/class/devfreq/fdab0000.npu/cur_freq)"
if [ -x /usr/bin/rknn_server ]; then
  strings /usr/bin/rknn_server 2>/dev/null | grep -m1 'build@'
fi
[ -r /usr/lib/librknnrt.so ] && strings /usr/lib/librknnrt.so 2>/dev/null | grep -m1 'librknnrt version'

line "Python / dependencies"
python3 --version 2>/dev/null || echo "python3 missing"
python3 - <<'PY' 2>/dev/null
import importlib
for m in ['numpy','scipy','cv2','open3d','grpc','rclpy','pypcd4',
          'PIL','pandas','docx','onnxruntime','rknn','rknnlite']:
    try:
        mod = importlib.import_module(m)
        print('%-12s %s' % (m, getattr(mod, '__version__', 'ok')))
    except Exception as exc:
        print('%-12s MISSING (%s)' % (m, type(exc).__name__))
PY

line "Devices"
lsusb 2>/dev/null || true
ls -l /dev/video* 2>/dev/null || echo "no /dev/video*"
ls -l /dev/ttyUSB* /dev/ttyACM* 2>/dev/null || true
