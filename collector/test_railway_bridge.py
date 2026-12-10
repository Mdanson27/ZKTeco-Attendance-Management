import pytest
from . import railway_bridge as b

def test_exact_fragmented():
    class Socket:
        def recv(self,n):return b"a"
    assert b.exact(Socket(),4)==b"aaaa"

def test_exact_eof():
    class Socket:
        def recv(self,n):return b""
    with pytest.raises(EOFError):b.exact(Socket(),4)

def test_fixed_destinations():
    assert b.ROUTES=={14370:("172.20.0.216",4370),14371:("192.168.5.201",4370),18080:("100.112.42.123",80)}
    assert b.PROXY==("127.0.0.1",1055)
