import asyncio
import time
from types import SimpleNamespace
from uuid import uuid4
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from . import dashboard

ISSUER="https://auth.example.test"
BASE=ISSUER+"/attendance/auth"
KEY=Ed25519PrivateKey.generate()
USER=str(uuid4())

def run(monkeypatch,changes=None,key=KEY,raw=None,identity=False):
    monkeypatch.setenv("NEON_AUTH_URL",BASE)
    monkeypatch.setattr(dashboard,"signing_keys",lambda url: SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=KEY.public_key())))
    claims={"sub":USER,"iss":ISSUER,"aud":ISSUER,"iat":int(time.time()),"exp":int(time.time())+300,"email":"automindsafrica@gmail.com","emailVerified":True}
    claims.update(changes or {})
    token=raw if raw is not None else jwt.encode(claims,key,algorithm="EdDSA",headers={"kid":"fixture"})
    return asyncio.run((dashboard.verified_identity if identity else dashboard.subject)("Bearer "+token))

def test_valid(monkeypatch):
    assert run(monkeypatch)==USER

@pytest.mark.parametrize("changes,status",[
    ({"email":"other@example.test"},403),
    ({"emailVerified":False},401),
    ({"banned":True},401),
    ({"exp":1},401),
    ({"iss":"https://other.example.test"},401),
    ({"aud":"another-app"},401),
    ({"sub":"invalid"},401),
])
def test_rejected(monkeypatch,changes,status):
    with pytest.raises(HTTPException) as exc:
        run(monkeypatch,changes)
    assert exc.value.status_code==status

def test_forgery(monkeypatch):
    with pytest.raises(HTTPException) as exc:
        run(monkeypatch,key=Ed25519PrivateKey.generate())
    assert exc.value.status_code==401

def test_invalid(monkeypatch):
    with pytest.raises(HTTPException) as exc:
        run(monkeypatch,raw="invalid-token")
    assert exc.value.status_code==401

def test_verified_hod_identity_is_not_hr_authority(monkeypatch):
    claims={"email":"department@example.test"}
    assert run(monkeypatch,claims,identity=True)=={"id":USER,"email":"department@example.test"}
    with pytest.raises(HTTPException) as exc:
        run(monkeypatch,claims)
    assert exc.value.status_code==403

@pytest.mark.parametrize("changes",[
    {"emailVerified":False},{"banned":True},{"exp":1},
    {"iss":"https://other.example.test"},{"aud":"another-app"},{"sub":"invalid"},{"email":""},
])
def test_hod_identity_rejects_invalid_claims(monkeypatch,changes):
    with pytest.raises(HTTPException) as exc:
        run(monkeypatch,{"email":"department@example.test",**changes},identity=True)
    assert exc.value.status_code==401
