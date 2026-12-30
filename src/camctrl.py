import queue
import logging
import threading
import time

import camsnap
from dhnetsdk import dhnetsdk

class CamCtrlThread(threading.Thread):
    def __init__(self, addr, port, username, password, logger=None, ) -> None:
        super().__init__()
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._address = addr
        self._port = port
        self._username = username
        self._password = password
        self._flag_stop = threading.Event()
        self._cam = None
        self._cam_manager = None
        self._cam_lock = threading.RLock()
        self._frame_queue = queue.Queue()
        self._lasttime_connect = 0
    def _init(self):
        self._cam_manager = dhnetsdk.get_device_manager(logger=self._logger)
        if not self._cam_manager:
            return False
    def _deinit(self):
        if self._cam:
            self._logger.debug('disconnect camera ...')
            res = self._cam_manager.disconnect(self._cam)
            if not res:
                self._logger.error('disconnect failed(%x)'%self._cam_manager.get_last_error())
            self._cam_manager = None
            dhnetsdk.release_device_manager()
            self._cam = None
    def _cam_frame_check(self):
        if self._cam and self._cam.frame_count():
            while True:
                frame = self._cam.get_frame()
                if not frame:
                    break
                self._frame_queue.put(frame)
        return True
    def clear_cache(self):
        while self._frame_queue.qsize() > 0:
            self._frame_queue.get()
        if self._cam:
            self._cam.clear_cache()
    def get_frame(self):
        if self._frame_queue.qsize() <= 0:
            return None
        return self._frame_queue.get()
    def snap_oneshot(self):
        if not self._cam:
            return False
        return self._cam.snap_oneshot()
    def snap_periodic(self, intv=1):
        if not self._cam:
            return False
        return self._cam.snap_periodic(intv_sec=intv)
    def snap_stop(self):
        if not self._cam:
            return False
        return self._cam.snap_stop()
    def _cam_status_check(self):
        if self._cam and self._cam.connected:
            return True
        if time.time() - self._lasttime_connect < 1:
            return True
        self._logger.debug('connect camera ...')
        self._lasttime_connect = time.time()
        cam = self._cam_manager.connect_device(addr=self._address, port=self._port, 
                username=self._username, password=self._password)
        if not cam:
            self._logger.error('fail to connect camera')
            return False
        with self._cam_lock:
            self._cam = cam
        return True
    def stop(self):
        self._flag_stop.set()
        self.join()
    def run(self) -> None:
        self._logger.info('start')
        self._init()
        while not self._flag_stop.is_set():
            self._cam_frame_check()
            self._cam_status_check()
            time.sleep(0.1)
        self._deinit()
        self._logger.info('exit')

class HWTCamCtrlThread(threading.Thread):
    def __init__(self, addr, username, password, logger=None, ) -> None:
        super().__init__()
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._address = addr
        self._username = username
        self._password = password
        self._flag_stop = threading.Event()
        self._cam = None
        self._cam_lock = threading.RLock()
        self._frame_queue = queue.Queue()
        self._lasttime_connect = 0
        self._action_queue = queue.Queue()

    def _init(self):
        self._cam = camsnap.HWTCamera(address=self._address, 
                username=self._username, password=self._password,
                logger=self._logger)
        
    def _deinit(self):
        pass
    
    def clear_cache(self):
        while self._frame_queue.qsize() > 0:
            self._frame_queue.get()
        
    def get_frame(self):
        if self._frame_queue.qsize() <= 0:
            return None
        return self._frame_queue.get()
    def snap_oneshot(self):
        self._action_queue.put(1)
    
    def stop(self):
        self._flag_stop.set()
        self.join()
    def run(self) -> None:
        self._logger.info('start')
        self._init()
        while not self._flag_stop.is_set():
            try:
                action = self._action_queue.get(block=True, timeout=0.1)
            except:
                continue
            if not action:
                break
            try:
                frame = self._cam.snap()
            except Exception as e:
                self._logger.error('snap failed, {}'.format(e))
                continue
            if frame:
                self._frame_queue.put(frame)
        self._deinit()
        self._logger.info('exit')