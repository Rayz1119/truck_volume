import logging
import multiprocessing
import queue
import sys
import shlex
import subprocess
import socket
import threading
import time

from collections import deque

import cv2

class CamFrame():
    def __init__(self, timstamp = None, content=None) -> None:
        self.timestamp = timstamp if timstamp else time.time()
        self.content = content
    
class RTSPProcess(multiprocessing.Process):
    def __init__(self, name = None, daemon = None, url=''):
        super().__init__(name=name, daemon=daemon)
        self.url = url
        self._q_in = multiprocessing.Queue()
        self._q_out = multiprocessing.Queue()
        self.flag_start = False
        self._cap = None
        self._cap_fps = None
        self._cap_max_cnt = None
        self._flag_stop = None
        self._flag_capture = None
        self._frame_queue = multiprocessing.Queue()
    def _init(self):
        self._flag_stop = threading.Event()
        self._flag_capture = threading.Event()
        pass
    def _deinit(self):
        pass
    def is_open(self):
        return self._cap and self._cap.isOpened()
    def _read_task(self):
        lasttime = 0
        intv = 1 / self._cap_fps
        while not self._flag_stop.is_set():
            if not self.is_open():
                break
            ret, frame = self._cap.read()
            if not ret:
                if not self.is_open():
                    self._logger.error('connection lost, try to reconnect ...')
                    self._cap.open(self._uri)
                continue
            if self._flag_capture.is_set():
                if time.time() - lasttime >= intv:
                    if self._frame_queue.full():
                        self._frame_queue.get()
                    self._frame_queue.put(CamFrame(content=frame))
                    lasttime = time.time()
                    if self._cap_max_count and self._frame_queue.qsize() >= self._cap_max_count:
                        self._flag_capture.clear()
    def _start_read_task(self):
        if self._read_thread:
            return True
        self._flag_stop.clear()
        self._read_thread = threading.Thread(target=self._read_task)
        self._read_thread.start()
        return True
    def _stop_read_task(self):
        if not self._read_thread:
            return True
        self._flag_stop.set()
        self._read_thread.join()
        self._read_thread = None
        return True
    def _open(self):
        if self._cap:
            return True
        url = 'rtsp://%s:%s@%s:%d/%s'%(self._username, self._password, 
                self._address, self._port, self._uri)
        self._cap = cv2.VideoCapture()
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._cap.open(self.url)
        if not self._cap.isOpened():
            self._cap = None
            return False
        self._start_read_task()
    def _snap_start(self, fps=1, max_count=10):
        if self._flag_capture.is_set():
            return False
        self._capture_fps = fps
        self._cap_max_count = max_count
        while not self._frame_queue.empty():
            self._frame_queue.get()
        self._flag_capture.set()
        return True
        self._cap_fps = fps
        self._cap_max_cnt = max_count
        if not self.is_open():
            self._open()
        
    def _snap_stop(self):
        pass
    def _msg_handle(self, msg):
        action = msg.get('action')
        params = msg.get('params')
        if action == 'start':
            self._snap_start(fps=params.get('fps', 1), max_count=params.get('max_count'))
        elif action == 'stop':
            self._snap_stop()
        

    def _loop(self):
        while True:
            try:
                msg = self._q_in.get()
            except:
                continue
            if not msg:
                break
            self._msg_handle(msg=msg)
    def _send_msg(self, action, params=None):
        self._q_in.put({'action':action, 'params':params})
    def _send_msg_out(self, action, params=None):
        self._q_out.put({'action':action, 'params':params})
    def _recv_msg(self, timeout=None):
        try:
            msg = self._q_out.get(timeout=timeout)
        except:
            return None
        return msg
    def snap_start(self, fps=1):
        self._send_msg('start', {'fps':1})
    def snap_stop(self):
        self._send_msg('stop')
    def recv_frame(self, timeout=None):
        try:
            frame = self._frame_queue.get(timeout=timeout)
        except:
            frame = None
        return frame
    def run(self):
        self._init()
        try:
            self._loop()
        except:
            pass
        self._deinit()

class CaptureThead(threading.Thread):
    def __init__(self, cap:cv2.VideoCapture, daemon = None):
        super().__init__(daemon=daemon)
        self._cap = cap
        self._queue = queue.Queue()
        self._flag_stop = threading.Event()
    def run(self):
        while not self._flag_stop.is_set():
            ret, frame = self._cap.read()
            if not ret:
                break
            self._queue.put(frame)
        self._cap.release()
    def read(self, timeout=0.1):
        return self._queue.get(timeout=timeout)
    def stop(self):
        self._flag_stop.set()


class RTSPCamera():
    def __init__(self, username, password, address, port=554, uri='', logger = None, cache_size=100) -> None:
        self._username = username
        self._password = password
        self._address = address
        self._port = port
        self._uri = uri
        self._cap = None
        self._read_thread = None
        self._flag_stop = threading.Event()
        self._frame_queue = queue.Queue(maxsize=cache_size)
        self._flag_capture = threading.Event()
        self._capture_fps = 1
        self._cap_max_count = 1
        self._frame_count = 0
        self._ts_read = 0
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)

    def _read_task(self):
        lasttime = 0
        intv = 1 / self._capture_fps
        ts_reconnect = 0
        cap_thread = None
        old_threads:list[threading.Thread] = []
        while not self._flag_stop.is_set():
            if old_threads:
                for t in old_threads[:]:
                    if not t.is_alive():
                        t.join()
                        self._logger.debug(f'remove capthread {t.name}')
                        old_threads.remove(t)
            if self._cap and not cap_thread:
                cap_thread = CaptureThead(self._cap)
                self._logger.debug(f'start capthread {cap_thread.name}')
                cap_thread.start()
            if cap_thread:
                try:
                    frame = cap_thread.read(timeout=0.5)
                except:
                    self._logger.error('connection lost')
                    cap_thread.stop()
                    old_threads.append(cap_thread)
                    cap_thread = None
                    self._cap = None
                    frame = None

            if not self._cap:
                if (time.time() - ts_reconnect > 0.1):
                    ts_reconnect = time.time()
                    url = 'rtsp://%s:%s@%s:%d/%s'%(self._username, self._password, 
                        self._address, self._port, self._uri)
                    self._logger.debug('try to reconnect ...')
                    cap = cv2.VideoCapture()
                    if cap.open(url):
                        self._cap = cap
                continue
            if self._flag_capture.is_set() and frame:
                if time.time() - lasttime >= intv:
                    if self._frame_queue.full():
                        self._frame_queue.get()
                    self._frame_queue.put(CamFrame(content=frame))
                    self._frame_count += 1
                    lasttime = time.time()
                    if self._cap_max_count and self._frame_count >= self._cap_max_count:
                        self._flag_capture.clear()
        if cap_thread:
            cap_thread.stop()    
            cap_thread.join()
            self._cap = None
        for t in old_threads:
            t.join()
                    
    def _start_read_task(self):
        if self._read_thread:
            return True
        self._flag_stop.clear()
        self._read_thread = threading.Thread(target=self._read_task)
        self._read_thread.start()
        return True
    def _stop_read_task(self):
        if not self._read_thread:
            return True
        self._flag_stop.set()
        self._read_thread.join()
        self._read_thread = None
        return True

    def _test_connection(self, timeout=10):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            result = sock.connect_ex((self._address, self._port))
            self._logger.debug(f'connect {self._address}:{self._port} with result code {result}')
            return result == 0  # 0 表示连接成功
        except Exception as e:
            self._logger.error(f"fail to connect: ", exc_info=sys.exc_info())
            return False
        finally:
            sock.close()
    def open(self):
        if self._cap:
            return True
        url = 'rtsp://%s:%s@%s:%d/%s'%(self._username, self._password, 
                self._address, self._port, self._uri)
        if not self._test_connection(timeout=5):
            self._logger.error('rtsp not available')
            return False
        self._cap = cv2.VideoCapture()
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        
        self._cap.open(url)
        if not self._cap.isOpened():
            self._cap = None
            return False
        self._start_read_task()
        return True
    def start_capture(self, fps=1, max_count = 0):
        if self._flag_capture.is_set():
            return False
        self._capture_fps = fps
        self._cap_max_count = max_count
        while not self._frame_queue.empty():
            self._frame_queue.get()
        self._flag_capture.set()
        self._frame_count = 0
        return True
    def stop_capture(self):
        self._flag_capture.clear()

    def get_frame(self, block=False):
        if not block and self._frame_queue.empty():
            return None
        return self._frame_queue.get()
    def get_latest_frame(self):
        ts = time.time()
        intv = 1 / self._capture_fps
        while not self._frame_queue.empty():
            frame = self._frame_queue.get()
            if abs(ts - frame.timestamp) < intv:
                return frame
        return None
            
    def frame_count(self):
        return self._frame_queue.qsize()
    def frame_ready(self):
        return self._frame_queue.qsize() > 0
    def is_open(self):
        return self._cap and self._cap.isOpened()
    def close(self):
        self._stop_read_task()
        if self._cap:
            self._cap.release()
            self._cap = None


class DahuaRTSPCamera(RTSPCamera):
    def __init__(self, username, password, address, port=554, channel=1, 
            subtype=0, cache_size=100, logger=None) -> None:
        uri = 'cam/realmonitor?channel=%d&subtype=%d'%(channel, subtype)
        super().__init__(username=username, password=password, address=address, 
                port=port, uri=uri, cache_size=cache_size, logger=logger)

class HikRTSPCamera(RTSPCamera):
    def __init__(self, username, password, address, port=554, codec='h264', 
            channel=1, subtype='main', cache_size=100, logger=None) -> None:
        uri = '%s/%d/%s/av_stream'%(codec, channel, subtype)
        super().__init__(username, password, address, port, uri=uri, 
                cache_size=cache_size, logger=logger)

class HikRTSPCamera2(RTSPCamera):
    def __init__(self, username, password, address, port=554, 
            channel=101, cache_size=100, logger=None) -> None:
        uri = 'Streaming/Channels/%d'%(channel)
        super().__init__(username, password, address, port, uri=uri, 
                cache_size=cache_size, logger=logger)
        

class HIKRtspProcess(multiprocessing.Process):
    def __init__(self, username, password, address, port=554, 
            channel=101, cache_size=100, loglevel=logging.DEBUG, 
            group = None, name = None, daemon = None,):
        super().__init__(group, name=name, daemon=daemon)
        self._q_in = multiprocessing.Queue()
        self._q_out = multiprocessing.Queue()
        self._frame_queue = multiprocessing.Queue()
        self._username = username
        self._password = password
        self._address = address
        self._port = port
        self._channel = channel
        self._cache_size = cache_size
        self._loglevel = loglevel
        self._logger = None
        self._cam = None
    def _log_init(self):
        logging.basicConfig(format='%(asctime)s: %(name)s->%(funcName)s [%(levelname)s] %(message)s', 
            level=self._loglevel)
        self._logger = logging.getLogger(self.__class__.__name__)

    def _init(self):
        self._log_init()
        self._cam = HikRTSPCamera2(username=self._username, password=self._password,
                address=self._address, port=self._port, channel=self._channel, 
                cache_size=self._cache_size)
        self._cam.open()
    def _deinit(self):
        if self._cam.is_open():
            self._cam.close()
        
    def _send_msg(self, name, params=None):
        self._q_in.put({'name':name, 'params':params})
    def _send_msg_out(self, name, params=None):
        self._q_out.put({'name':name, 'params':params})
    def _msg_handle(self, msg):
        name = msg.get('name')
        params = msg.get('params')
        if name == 'start':
            self._cam.start_capture(fps=params.get('fps', 1), 
                    max_count=params.get('max_count'))
        elif name == 'stop':
            self._cam.stop_capture()
    def _convert_jpg(self, frame):
        success, content = cv2.imencode('.jpg', frame.content)
        if not success:
            return None
        frame.content = content.tobytes()
        return frame
    def _loop(self):
        while True:
            frame =  self._cam.get_frame(block=False)
            if frame:
                frame = self._convert_jpg(frame)
                if frame:
                    self._frame_queue.put(frame)
            try:
                msg = self._q_in.get(timeout=0.1)
            except:
                continue
            if not msg:
                break
            self._msg_handle(msg=msg)
    def run(self):
        self._init()
        self._logger.info('start')
        try:
            self._loop()
        except:
            self._logger.error('error', exc_info=sys.exc_info())
            pass
        self._deinit()
        self._logger.info('exit')
    def snap_start(self, fps=1, max_count=0):
        self._send_msg('start', {'fps':1, 'max_count':max_count})
    def snap_stop(self):
        self._send_msg('stop')
    def recv_frame(self, timeout=None):
        try:
            frame = self._frame_queue.get(timeout=timeout)
        except:
            frame = None
        return frame
    def stop(self):
        self._q_in.put(None)
        self.join()
