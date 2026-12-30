import os
from datetime import datetime

import cv2
import ffmpeg
import numpy as np
def main(source, data_path=''):
    args = {
        "rtsp_transport": "tcp",
        "fflags": "nobuffer",
        "flags": "low_delay"
    }    # 添加参数
    probe = ffmpeg.probe(source)
    cap_info = next(x for x in probe['streams'] if x['codec_type'] == 'video')
    print("fps: {}".format(cap_info['r_frame_rate']))
    width = cap_info['width']           # 获取视频流的宽度
    height = cap_info['height']         # 获取视频流的高度
    up, down = str(cap_info['r_frame_rate']).split('/')
    fps = eval(up) / eval(down)
    print("fps: {}".format(fps))    # 读取可能会出错错误
    process1 = (
        ffmpeg
        .input(source, **args)
        .output('pipe:', format='rawvideo', pix_fmt='rgb24')
        .overwrite_output()
        .run_async(pipe_stdout=True)
    )

    in_bytes = process1.stdout.read(width * height * 3)     # 读取图片
    if not in_bytes:
        process1.kill()
        return False
    # 转成ndarray
    in_frame = (
        np
        .frombuffer(in_bytes, np.uint8)
        .reshape([height, width, 3])
    )
    # in_frame = cv2.resize(in_frame, (1280, 720))   # 改变图片尺寸
    frame = cv2.cvtColor(in_frame, cv2.COLOR_RGB2BGR)  # 转成BGR
    filename = datetime.now().strftime('%Y%m%d%H%M%S_%f')
    cv2.imwrite(os.path.join(data_path, '%s.jpg'%filename), frame)
        
    process1.kill()             # 关闭


if __name__ == "__main__":
    # 相机地址和凭据通过环境变量提供，不写入代码
    camera_ip = os.environ.get("CAMERA_IP", "")    # 摄像头ip
    camera_login_user = os.environ.get("CAMERA_USER", "")
    camera_login_pwd = os.environ.get("CAMERA_PASSWORD", "")
    camera_channel = int(os.environ.get("CAMERA_CHANNEL", "0"))      # 选择主码流，还是辅码流
    if not camera_ip:
        raise SystemExit("请设置环境变量 CAMERA_IP、CAMERA_USER、CAMERA_PASSWORD（可选 CAMERA_CHANNEL）")

    alhua_rtsp = f"rtsp://{camera_login_user}:{camera_login_pwd}@{camera_ip}/cam/realmonitor?channel=1&subtype={camera_channel}"

    main(alhua_rtsp)
