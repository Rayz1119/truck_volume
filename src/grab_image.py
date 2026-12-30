import os
import sys
import time
from datetime import datetime

import cv2
from PIL import Image
def grab_image(url, out_path=''):
    if not os.path.exists(out_path):
        return False
    cap = cv2.VideoCapture()
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    cap.open(url)
    if not cap.isOpened():
        return False
    fps = cap.get(cv2.CAP_PROP_FPS)
    fmt = cap.get(cv2.CAP_PROP_FORMAT)
    print('fps:%d, fmt:%d'%(fps, fmt))
    cnt = 0
    lasttime = 0
    while cnt < 3:
        ts = time.time()
        ret, frame = cap.read()
        if not ret:
            continue
        print("frame timecost:%f"%( time.time() - ts))
        if time.time() - lasttime >= 1:
            cnt += 1
            lasttime = time.time()
            filename = datetime.now().strftime('%Y%m%d%H%M%S_%f')
            cv2.imwrite(os.path.join(out_path, '%s.jpg'%filename), frame)
    return True

if __name__ == '__main__':
    if len(sys.argv) < 3:
        exit(0)
    grab_image(sys.argv[1], sys.argv[2])