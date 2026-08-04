from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def login(email, password):
    r = client.post('/api/auth/login', json={'email': email, 'password': password})
    assert r.status_code == 200
    return {'Authorization': 'Bearer ' + r.json()['access_token']}

def test_login_and_catalogs():
    with client:
        h = login('operador@solar.local', 'Operador123!')
        r = client.get('/api/catalogos', headers=h)
        assert r.status_code == 200
        assert r.json()['locais']
        assert r.json()['skus']
        assert r.json()['vasilhames']

def test_login_rejects_empty_credentials():
    with client:
        r = client.post('/api/auth/login', json={'email': '', 'password': ''})
        assert r.status_code == 401
