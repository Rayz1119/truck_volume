import ctypes
import logging
import time
from dhnetsdk import dhnetsdk_wrapper

from queue import Queue
class DeviceManager():
    def __init__(self, logger=None) -> None:
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._c_on_snap_recv = dhnetsdk_wrapper.SNAP_REV_CALLBACK(self._on_snap_recv)
        self._c_on_disconnect = dhnetsdk_wrapper.DISCONNECT_CALLBACK(self._on_disconnect)
        dhnetsdk_wrapper.CLIENT_Init(cbDisConnect=self._c_on_disconnect)
        dhnetsdk_wrapper.CLIENT_SetSnapRevCallBack(self._c_on_snap_recv, 0)
        self._device_index = {}
        self._flag_clean = False
    def __del__(self):
        self.clean_up()
    def _on_disconnect(self, loginid, ip, port, dwUser):
        device = self._find_device(loginid=loginid)
        if not device:
            return 
        device.connected = False
        self._unregister_device(loginid=loginid)

    def _register_device(self, loginid, device):
        self._device_index['%d'%loginid] = device
    def _find_device(self, loginid):
        return self._device_index.get('%d'%loginid)
    def _unregister_device(self, loginid):
        key = '%d'%loginid
        if self._device_index.get(key):
            del self._device_index[key]
        return True

    def _on_snap_recv(self, loginid, pbuf, revlen, encodetype, seq, dwUser):
        device = self._find_device(loginid=loginid)
        if not device:
            return 
        image = ctypes.string_at(pbuf, revlen)
        device._on_snap_recv(image=image, encodetype=encodetype, seq=seq)
        
    def connect_device(self, addr, port, username, password):
        loginid = dhnetsdk_wrapper.CLIENT_LoginWithHighLevelSecurity(ip_addr=addr, 
                        port=port, username=username, password=password)
        if not loginid:
            return None
        device = Device(loginid=loginid, manager=self, logger=self._logger)
        self._register_device(loginid=loginid, device=device)
        return device
    def disconnect(self, device):
        if self._find_device(device.loginid):
            res = dhnetsdk_wrapper.CLIENT_Logout(device.loginid)
            if not res:
                return False
            device.connected = False
            self._unregister_device(device.loginid)
        return True

    def get_last_error(self):
        err = dhnetsdk_wrapper.CLIENT_GetLastError()
        return err
    def clean_up(self):
        if self._flag_clean:
            return
        dhnetsdk_wrapper.CLIENT_Cleanup()
        self._flag_clean = True
_device_manager = None

def get_device_manager(logger=None):
    global _device_manager
    if not _device_manager:
        _device_manager = DeviceManager(logger=logger)
    return _device_manager
def release_device_manager():
    global _device_manager
    if _device_manager:
        _device_manager.clean_up()
        _device_manager = None

class CamFrame():
    ENCODE_TYPE_MPEG4_I_FRAME = 0
    ENCODE_TYPE_JPEG = 10
    def __init__(self, encodetype, timstamp = None, content=None) -> None:
        self.timestamp = timstamp if timstamp else time.time()
        self.content = content
        self.encodetype = encodetype
    def is_jpeg(self):
        return self.encodetype == self.ENCODE_TYPE_JPEG

class Device():
    SNAP_MODE_STOP = -1
    SNAP_MODE_ONESHOT = 0
    SNAP_MODE_PERIODIC = 1
    SNAP_MODE_CONTINIOUS = 2

    def __init__(self, loginid, manager, logger=None) -> None:
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self.loginid = loginid
        self._manager = manager
        self._frame_queue = Queue()
        self.connected = True
    def _on_snap_recv(self, image, seq, encodetype):
        ts = time.time()
        self._frame_queue.put(CamFrame(encodetype=encodetype, timstamp=ts, content=image))
        self._logger.debug('recv frame')

    def snap_oneshot(self):
        res = dhnetsdk_wrapper.CLIENT_SnapPictureEx(self.loginid, channel=0, quality=1, 
                imagesize=0, mode=self.SNAP_MODE_ONESHOT, intersnap=0, seq=0)
        if not res:
            errno = self._manager.get_last_error()
            self._logger.error('snap failed(%s)'%(hex(errno)))
        return res
    def snap_periodic(self, intv_sec):
        res = dhnetsdk_wrapper.CLIENT_SnapPictureEx(self.loginid, channel=0, quality=1, 
                imagesize=0, mode=self.SNAP_MODE_PERIODIC, intersnap=intv_sec, seq=0)
        if not res:
            errno = self._manager.get_last_error()
            self._logger.error('snap failed(%s)'%(hex(errno)))
        return res
    def snap_stop(self):
        res = dhnetsdk_wrapper.CLIENT_SnapPictureEx(self.loginid, seq=0, 
                mode=self.SNAP_MODE_STOP)
        if not res:
            errno = self._manager.get_last_error()
            self._logger.error('snap failed(%s)'%(hex(errno)))
        return res
    def frame_count(self):
        return self._frame_queue.qsize()
    def get_frame(self):
        if self._frame_queue.qsize() <= 0:
            return None
        return self._frame_queue.get()
    def clear_cache(self):
        while self._frame_queue.qsize() > 0:
            self._frame_queue.get()
        return True
