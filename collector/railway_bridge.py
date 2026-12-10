"""Demo-only loopback TCP forwarding through Tailscale userspace SOCKS5.
No public listeners. Only the three known GAZ destinations are permitted.
"""
import logging
import selectors
import socket
import socketserver
import struct
import threading

ROUTES={14370:("172.20.0.216",4370),14371:("192.168.5.201",4370),18080:("100.112.42.123",80)}
PROXY=("127.0.0.1",1055)

def exact(sock,n):
    out=bytearray()
    while len(out)<n:
        block=sock.recv(n-len(out))
        if not block:raise EOFError("Incomplete SOCKS reply")
        out.extend(block)
    return bytes(out)

def connect_target(port):
    ip,remote_port=ROUTES[port]
    sock=socket.create_connection(PROXY,timeout=20)
    try:
        sock.sendall(b"\x05\x01\x00")
        if exact(sock,2)!=b"\x05\x00":raise OSError("SOCKS negotiation failed")
        sock.sendall(b"\x05\x01\x00\x01"+socket.inet_aton(ip)+struct.pack("!H",remote_port))
        header=exact(sock,4)
        if header[:3]!=b"\x05\x00\x00":raise OSError("SOCKS target unavailable")
        length={1:4,4:16}.get(header[3])
        if header[3]==3:length=exact(sock,1)[0]
        if length is None:raise OSError("Unexpected SOCKS address")
        exact(sock,length+2)
        sock.settimeout(60)
        return sock
    except BaseException:
        sock.close()
        raise

class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            with connect_target(self.server.server_address[1]) as remote:
                self.request.settimeout(60)
                with selectors.DefaultSelector() as sel:
                    sel.register(self.request,selectors.EVENT_READ,remote)
                    sel.register(remote,selectors.EVENT_READ,self.request)
                    while sel.get_map():
                        for key,_ in sel.select(60):
                            data=key.fileobj.recv(65536)
                            if data:key.data.sendall(data)
                            else:
                                sel.unregister(key.fileobj)
                                try:key.data.shutdown(socket.SHUT_WR)
                                except OSError:pass
                        # A blocked transfer is terminated by the caller timeout.
        except (OSError,EOFError):
            logging.warning("GAZ private route %s unavailable",self.server.server_address[1])

class Server(socketserver.ThreadingTCPServer):
    daemon_threads=True
    allow_reuse_address=True

def main():
    servers=[Server(("127.0.0.1",port),Handler) for port in ROUTES]
    threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in servers]
    for t in threads:t.start()
    for t in threads:t.join()

if __name__=="__main__":main()
