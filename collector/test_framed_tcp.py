from struct import pack
import pytest
from zk import const
from .framed_tcp import read_frame, FramedZK

def frame(cmd,payload=b""):
    raw=pack("<4H",cmd,0,1,1)+payload
    return pack("<HHI",const.MACHINE_PREPARE_DATA_1,const.MACHINE_PREPARE_DATA_2,len(raw))+raw

class Socket:
    def __init__(self,data):self.data=data
    def recv(self,n):
        n=min(n,3);out=self.data[:n];self.data=self.data[n:];return out

def test_fragmented_and_coalesced_frames():
    s=Socket(frame(const.CMD_DATA,b"abc")+frame(const.CMD_ACK_OK))
    assert read_frame(s)[1][8:]==b"abc"
    assert read_frame(s)[1][:2]==pack("<H",const.CMD_ACK_OK)
    assert s.data==b""

def test_truncated_frame_fails_closed():
    with pytest.raises(EOFError):read_frame(Socket(frame(const.CMD_DATA,b"abc")[:-1]))

def test_multi_frame_prepared_data():
    obj=object.__new__(FramedZK)
    obj._ZK__response=const.CMD_PREPARE_DATA
    obj._ZK__data=pack("<I",6)
    obj._ZK__sock=Socket(frame(const.CMD_DATA,b"abc")+frame(const.CMD_DATA,b"def")+frame(const.CMD_ACK_OK))
    assert obj._ZK__recieve_chunk()==b"abcdef"
    assert obj._ZK__sock.data==b""
