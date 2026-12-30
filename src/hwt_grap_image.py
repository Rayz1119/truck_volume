import logging
import os
from datetime import datetime
from camsnap import HWTCamera

def get_logger(format='%(asctime)s: %(funcName)s [%(levelname)s] %(message)s', level=logging.DEBUG):
    formatter = logging.Formatter(format)
    formatter.default_msec_format = '%s,%07.3f'
    handler = logging.StreamHandler()
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(formatter)
    logger = logging.getLogger('main')
    logger.addHandler(handler)
    logger.setLevel(level)
    return logger
def grab_image(logger=None):
    if logger:
        logger.info('start ...')
    address = os.environ.get('HWT_CAMERA_ADDRESS', '')
    username = os.environ.get('HWT_CAMERA_USERNAME', '')
    password = os.environ.get('HWT_CAMERA_PASSWORD', '')
    if not address:
        if logger:
            logger.error('HWT_CAMERA_ADDRESS 未设置，请在环境变量中配置相机地址、用户名和密码')
        return
    cam = HWTCamera(address=address, username=username, password=password, logger=logger)
    frame = cam.snap()
    if logger:
        logger.info('finish')
    if not frame:
        return
    filename = frame.name
    if not filename:
        filename = '%s.jpg'%(datetime.now().strftime('%Y-%m-%d_%H%M%S_%f'))
    with open(filename, 'wb') as fp:
        fp.write(frame.content)

if __name__ == '__main__':
    logger = get_logger()
    grab_image(logger)
