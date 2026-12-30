HEADER_DIFOP = b'\xa5\xff\x00\x5a\x11\x11\x55\x55'
HEADER_UCWP = b'\xaa\x00\xff\x11\x22\x22\xaa\xaa'

class PacketFields():
    def __init__(self, name, offset, length, fmt) -> None:
        self.name = name
        self.offset = offset
        self.length = length
        self.fmt = fmt

class DIFOPPacket():
    SIZE = 1206
    FIELDS = []