"""Experimental exact-length TCP framing for pyzk 0.9.
Read-only operations only; the adapter is opt-in until hardware validated.
"""
from struct import unpack
from zk import ZK, const
from zk.exception import ZKNetworkError, ZKErrorConnection, ZKErrorResponse

MAX_FRAME=4*1024*1024

def read_exact(sock,count):
    out=bytearray()
    while len(out)<count:
        piece=sock.recv(count-len(out))
        if not piece:raise EOFError("Scanner closed TCP stream")
        out.extend(piece)
    return bytes(out)

def read_frame(sock):
    top=read_exact(sock,8)
    a,b,n=unpack("<HHI",top)
    if (a,b)!=(const.MACHINE_PREPARE_DATA_1,const.MACHINE_PREPARE_DATA_2) or not 8<=n<=MAX_FRAME:
        raise ValueError("Invalid scanner TCP frame")
    packet=read_exact(sock,n)
    return top,packet

class FramedZK(ZK):
    def _ZK__send_command(self,command,command_string=b"",response_size=8):
        if not self.tcp:
            raise ZKNetworkError("TCP scanner required")
        if command not in (const.CMD_CONNECT,const.CMD_AUTH) and not self.is_connect:
            raise ZKErrorConnection("Not connected")
        packet=self._ZK__create_header(command,command_string,self._ZK__session_id,self._ZK__reply_id)
        sock=self._ZK__sock
        try:
            sock.sendall(self._ZK__create_tcp_top(packet))
            top,raw=read_frame(sock)
        except Exception as e:
            raise ZKNetworkError(str(e)) from e
        self._ZK__tcp_data_recv=top+raw
        self._ZK__tcp_length=len(raw)
        self._ZK__header=unpack("<4H",raw[:8])
        self._ZK__data_recv=raw
        self._ZK__response=self._ZK__header[0]
        self._ZK__reply_id=self._ZK__header[3]
        self._ZK__data=raw[8:]
        return {"status":self._ZK__response in (const.CMD_ACK_OK,const.CMD_PREPARE_DATA,const.CMD_DATA),"code":self._ZK__response}

    def _ZK__recieve_chunk(self):
        if self._ZK__response==const.CMD_DATA:
            return self._ZK__data
        if self._ZK__response!=const.CMD_PREPARE_DATA:
            raise ZKErrorResponse("Unexpected data response")
        size=self._ZK__get_data_size()
        if not 0<=size<=MAX_FRAME:raise ZKErrorResponse("Invalid prepared size")
        data=bytearray()
        while len(data)<size:
            _,raw=read_frame(self._ZK__sock)
            command=unpack("<H",raw[:2])[0]
            if command!=const.CMD_DATA or len(raw)==8 or len(data)+len(raw)-8>size:
                raise ZKErrorResponse("Invalid prepared data frame")
            data.extend(raw[8:])
        _,raw=read_frame(self._ZK__sock)
        if unpack("<H",raw[:2])[0]!=const.CMD_ACK_OK:
            raise ZKErrorResponse("Missing final acknowledgement")
        return bytes(data)
