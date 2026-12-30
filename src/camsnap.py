import hashlib
import logging
import re
import time

import requests

from requests_toolbelt.multipart import decoder

class CamFrame():
    def __init__(self, timstamp = None, mime=None, content=None, name=None) -> None:
        self.timestamp = timstamp if timstamp else time.time()
        self.mime = mime
        self.content = content
        self.name = name
    def is_jpeg(self):
        return True

class DahuaCamera():
    def __init__(self, address, username, password, logger=None) -> None:
        self._address = address
        self._username = username
        self._password = password
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
    
    def snap(self, channel=1):
        url = "http://%s/cgi-bin/snapshot.cgi?channel=%d"%(self._address, channel)
        # 发送初始请求获取摘要身份验证参数
        response = requests.get(url)
        nonce = response.headers['WWW-Authenticate'].split('nonce="')[1].split('"')[0]
        realm = response.headers['WWW-Authenticate'].split('realm="')[1].split('"')[0]
        username = self._username
        password = self._password
        # 生成摘要身份验证的响应值
        ha1 = hashlib.md5((username + ":" + realm + ":" + password).encode()).hexdigest()
        ha2 = hashlib.md5(("GET:" + url).encode()).hexdigest()
        response = hashlib.md5((ha1 + ":" + nonce + ":00000001:randomstring:auth:" + ha2).encode()).hexdigest()

        # 构造请求头
        headers = {
            'Authorization': f'Digest username="{username}", realm="{realm}", nonce="{nonce}", uri="{url}", qop=auth, nc=00000001, cnonce="randomstring", response="{response}"'
        }

        # 发送带有摘要身份验证的请求
        response = requests.get(url, headers=headers)

        # 处理服务器的响应
        if response.status_code != 200:
            self._logger.debug("request failed:%d"%response.status_code)
            return None
        content_type = response.headers.get('Content-Type')
        self._logger.debug("request success, type:%s, size:%d"%(content_type, len(response.content)))
        return CamFrame(mime=content_type, content=response.content)
    


class HWTCamera():
    def __init__(self, address, username, password, logger=None) -> None:
        self._address = address
        self._username = username
        self._password = password
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
    def snap(self, channel=101):
        url = "https://%s/SDCAPI/V1.0/Storage/Snapshot/SnapAction"%(self._address)
        payload = {
            "channelId":102
        }
        response = requests.post(url, json=payload, 
                      auth=requests.auth.HTTPDigestAuth(self._username, self._password),
                      verify=False)
        content_type = response.headers.get('Content-Type')

        # self._logger.debug("request success, status:{:d}, headers:{}, size:{:d}".format(response.status_code, response.headers, len(response.content)))
        multipart_data = decoder.MultipartDecoder.from_response(response=response)
        for part in multipart_data.parts:
            content_type = part.headers.get(b'Content-Type')
            if not content_type:
                continue
            if content_type.find(b'application/jpeg;') >= 0:
                cd = part.headers.get(b'Content-Disposition')
                filename = None
                if cd:
                    res = re.search(r'filename="(?P<filename>\S+)"', cd.decode())
                    if res:
                        filename = res.group('filename')
                return CamFrame(mime=content_type, content=part.content, name=filename)
        return None