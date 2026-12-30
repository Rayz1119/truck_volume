import os
import sys

from ctypes import *

libpath = os.path.join(os.path.dirname(__file__), 'lib/libdhnetsdk.so')
dll = CDLL(libpath)

DISCONNECT_CALLBACK = CFUNCTYPE(None, c_long, c_char_p, c_long, c_long)
if hasattr(dll, 'CLIENT_Init'):
    def CLIENT_Init(cbDisConnect=None, dwUser=0):
        """
        @brief      初始化SDK, 在调用SDK另外函数之前调用
        @param callback 断线回调函数，通知用户当前断开网络的设备，如果调用SDK的ClIENT_Logout函数主动断开的设备不作断线回调，
                        设置为NULL时不回调
        @param dwUser 用户数据
        @return     bool
        """

        ret = dll.CLIENT_Init(cbDisConnect, c_long(dwUser))
        return True if ret else False

if hasattr(dll, 'CLIENT_GetLastError'):
    dll.CLIENT_GetLastError.restype = c_uint
    def CLIENT_GetLastError():
        """
        @brief     获取函数执行的错误码
        @return     int
        """

        return dll.CLIENT_GetLastError()
        

if hasattr(dll, 'CLIENT_Cleanup'):
    def CLIENT_Cleanup():
        """
        @brief      清空SDK, 释放占用的资源，在所有的SDK函数之后调用
        """
        dll.CLIENT_Cleanup()
        return True

class NET_IN_LOGIN_WITH_HIGHLEVEL_SECURITY(Structure):
    _fields_ = [
        ('dwSize', c_uint),     #结构体大小
        ('szIP', c_char * 64),  #设备IP 
        ('nPort', c_int), #设备端口
        ('szUserName', c_char * 64), #用户名
        ('szPassword', c_char * 64),  #用户密码 
        ('emSpecCap', c_int),  #用户密码 
        ('byReserved', c_ubyte * 4),  #设备支持的能力，值为2表示主动侦听模式下的用户登陆(车载dvr登录),
        ('pCapParam', c_void_p),  #对nSpecCap 的补充参数，nSpecCap = 2时，pCapParam填充设备序列号字串(车载dvr登录) 
    ]
class NET_DEVICEINFO_Ex(Structure):
    _fields_ = [
        ('sSerialNumber', c_ubyte * 48),     #序列号
        ('nAlarmInPortNum', c_int),  #DVR报警输入个数
        ('nAlarmOutPortNum', c_int), #DVR报警输出个数
        ('nDiskNum', c_int),         #DVR硬盘个数 
        ('nDVRType', c_int),  #DVR类型, 见DHDEV_SYSTEM_ATTR_CFG  
        ('nChanNum', c_int),  #DVR通道个数
        ('byLimitLoginTime', c_byte),  #在线超时时间，为0表示不限制登陆，非0表示限制的分钟数
        ('byLeftLogTimes', c_byte),  #当登陆失败原因为密码错误时，通过此参数通知用户，剩余登陆次数，为0时表示此参数无效
        ('bReserved', c_byte * 2),  #保留字节
        ('nLockLeftTime', c_int),  #当登陆失败，用户解锁剩余时间（秒数）, -1表示设备未设置该参数
        ('Reserved', c_char * 32),  #保留字节
    ]
class NET_OUT_LOGIN_WITH_HIGHLEVEL_SECURITY(Structure):
    _fields_ = [
        ('dwSize', c_uint),     #结构体大小
        ('stuDeviceInfo', NET_DEVICEINFO_Ex),  #设备信息
        ('nError', c_int), #错误码
        ('byReserved', c_byte * 132), #保留字段 

    ]
if hasattr(dll, 'CLIENT_LoginWithHighLevelSecurity'):
    dll.CLIENT_LoginWithHighLevelSecurity.restype = c_long
    def CLIENT_LoginWithHighLevelSecurity(ip_addr, port, username, password):
        """
        @brief      登录设备
        @param      inParam 设备登录输入参数(@NET_IN_LOGIN_WITH_HIGHLEVEL_SECURITY)
        @param      outParam    设备登录输出参数(@NET_OUT_LOGIN_WITH_HIGHLEVEL_SECURITY)
        @return 成功返回非0(登录句柄)，失败返回0。
        """
        outParam = NET_OUT_LOGIN_WITH_HIGHLEVEL_SECURITY()
        inParam = NET_IN_LOGIN_WITH_HIGHLEVEL_SECURITY()
        inParam.dwSize = sizeof(inParam)
        inParam.szIP = ip_addr.encode()
        inParam.nPort = port
        inParam.szUserName = username.encode()
        inParam.szPassword = password.encode()
        inParam.emSpecCap = 0
        outParam.dwSize = sizeof(outParam)

        return dll.CLIENT_LoginWithHighLevelSecurity(byref(inParam), byref(outParam))

if hasattr(dll, 'CLIENT_Logout'):
    def CLIENT_Logout(loginid):
        """
        @brief      登出设备
        @param      loginid 设备登录句柄
        @return bool
        """
        return dll.CLIENT_Logout(c_long(loginid))

class SNAP_PARAMS(Structure):
    _fields_ = [
        ('Channel', c_uint),     #抓图的通道
        ('Quality', c_uint),  #画质；1~6
        ('ImageSize', c_uint), #画面大小；0：QCIF，1：CIF，2：D1 
        ('mode', c_uint), #抓图模式；0：表示请求一帧，1：表示定时发送请求，2：表示连续请求
        ('InterSnap', c_uint), #时间单位秒；若mode=1表示定时发送请求时，此时间有效
        ('CmdSerial', c_uint), #请求序列号
        ('Reserved', c_uint * 4), #保留

    ]
if hasattr(dll, 'CLIENT_SnapPictureEx'):
    def CLIENT_SnapPictureEx(loginid, seq, channel=0,  quality=1, imagesize=0, mode=-1, intersnap=0):
        """
        @brief  抓图请求扩展接口
        @param  loginid     设备登录句柄
        @param  channel     抓图通道
        @param  quality     画质；1~6
        @param  imagesize   画面大小；0：QCIF，1：CIF，2：D1 
        @param  intersnap   时间单位秒；若mode=1表示定时发送请求时，此时间有效
        @param  seq         请求序列号
        @return bool
        """
        params = SNAP_PARAMS()
        params.Channel = channel
        params.Quality = quality
        params.ImageSize = imagesize
        params.mode = mode
        params.InterSnap = intersnap
        params.CmdSerial = seq

        res = dll.CLIENT_SnapPictureEx(c_long(loginid), byref(params))
        return True if res else False

SNAP_REV_CALLBACK = CFUNCTYPE(None, c_longlong, POINTER(c_ubyte), c_uint, c_uint, c_uint, c_uint) 
if hasattr(dll, 'CLIENT_SetSnapRevCallBack'):
    def CLIENT_SetSnapRevCallBack(callback, user_data):
        """
        @brief  设置抓图回调函数
        @param  callback     回到接口
        @param  user_data    用户数据地址
        @return None
        """
        dll.CLIENT_SetSnapRevCallBack(callback, user_data)