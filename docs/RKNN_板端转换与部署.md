# RKNN（NPU）板端转换与部署

板子：RK3588 / aarch64 / Ubuntu 24.04 / Python 3.12。RKNN Toolkit2 2.5.0 提供
aarch64 的 cp312 wheel，因此可以在板子上**尝试**直接转换；官方更推荐 x86_64
Ubuntu，如果板端转换报错，请改用 x86_64 机器，操作相同。

## 需要拷到板子 /root 的文件

```text
lidar_app_ubuntu2404_deploy.zip     最新代码（含 convert_rknn.py、calib_state4）
offline_rknn_toolkit_aarch64.zip    约 245MB，转换环境（rknn-toolkit2 2.5.0 + torch 2.2 等）
offline_rknnlite_aarch64.zip        约 15MB，板端推理（rknn-toolkit-lite2 + numpy 2）
rknn_runtime_aarch64.zip            约 2MB，librknnrt.so / rknn_server
```

## 1. 更新代码和校准集

```bash
cd /root
mkdir -p /tmp/lidar_new
python3 -m zipfile -e /root/lidar_app_ubuntu2404_deploy.zip /tmp/lidar_new
cp /tmp/lidar_new/tools/convert_rknn.py /root/lidar_app/tools/
cp /tmp/lidar_new/tools/vision_classify.py /root/lidar_app/tools/
cp -r /tmp/lidar_new/models/calib_state4 /root/lidar_app/models/
cp /tmp/lidar_new/models/state4_v3.onnx /root/lidar_app/models/
```

## 2. 安装转换工具（独立目录，不影响现有 numpy 1.26.4）

```bash
python3 -m zipfile -e /root/offline_rknn_toolkit_aarch64.zip /root/rknnwheels

PYTHONPATH=/root/pip_pkg python3 -m pip install \
  --no-index --find-links /root/rknnwheels \
  --target /opt/rknn_toolkit \
  --break-system-packages \
  rknn-toolkit2==2.5.0
```

## 3. 在板子上转换 ONNX → RKNN

```bash
PYTHONPATH=/opt/rknn_toolkit python3 /root/lidar_app/tools/convert_rknn.py \
  --onnx /root/lidar_app/models/state4_v3.onnx \
  --calib-dir /root/lidar_app/models/calib_state4 \
  --out /root/lidar_app/models/state4_v3.rknn
```

转换可能需要几分钟。成功后会有：

```text
/root/lidar_app/models/state4_v3.rknn
```

## 4. 安装 RKNN Runtime 和 Lite2

```bash
python3 -m zipfile -e /root/rknn_runtime_aarch64.zip /root/rknn_runtime
sudo install -m 644 /root/rknn_runtime/librknnrt.so /usr/lib/
sudo install -m 644 /root/rknn_runtime/librknnmrt.so /usr/lib/
sudo install -m 755 /root/rknn_runtime/rknn_server /usr/bin/
sudo install -m 755 /root/rknn_runtime/start_rknn.sh /usr/bin/
sudo install -m 755 /root/rknn_runtime/restart_rknn.sh /usr/bin/
sudo ldconfig
```

安装 Lite2 到独立目录：

```bash
python3 -m zipfile -e /root/offline_rknnlite_aarch64.zip /root/rknnlite_wheels

PYTHONPATH=/root/pip_pkg python3 -m pip install \
  --no-index --find-links /root/rknnlite_wheels \
  --target /opt/lidar_app/rknnlibs \
  --break-system-packages \
  rknn-toolkit-lite2==2.5.0
```

## 5. NPU 推理测试

```bash
PYTHONPATH=/opt/lidar_app/rknnlibs:/opt/lidar_app/pylibs \
python3 /root/lidar_app/tools/vision_classify.py \
  --model /root/lidar_app/models/state4_v3.rknn \
  --image /root/20260624/<session>/image/xxx.jpg
```

`vision_classify.py` 会自动按 `.rknn` 后缀选 RKNN 后端；RKNN 模型是
`mean=0/std=255` 配置，因此脚本对 RKNN 输入传 0~255 RGB、NCHW。

## 如果板端转换失败

在任意 Ubuntu x86_64（22.04/24.04）上安装 `rknn-toolkit2==2.5.0` 后，运行同一个
`convert_rknn.py` 即可；生成的 `.rknn` 可以直接拷到板子上用。

在 RKNN 转好之前，板子可以继续用 ONNX CPU 模式运行 `state4_v3.onnx`。
