import sys, os, json; sys.path.insert(0, '.')
os.environ['ACCESS_CODE'] = 'letmein'; os.environ['USE_STUB'] = '1'
from fastapi.testclient import TestClient
from api.index import app
c = TestClient(app); H = {'x-access-code': 'letmein'}

def test_health_open_and_data_closed():
    assert c.get('/api/health').json()['ok']
    assert c.get('/api/demo').status_code == 401 and c.post('/api/process', json={'leads': []}).status_code == 401
    assert c.get('/api/demo', headers={'x-access-code': 'nope'}).status_code == 401

def test_demo_round_trip_and_injection():
    leads = c.get('/api/demo', headers=H).json(); assert 10 <= len(leads) <= 25
    r = c.post('/api/process', json={'leads': leads, 'arrived': '2026-11-30T10:00:00'}, headers=H).json()
    assert len(r['rows']) == len(leads)
    inj = [x for x in r['rows'] if x['decision']['lead_id'] == 'DEMO-INJECT'][0]
    sent = json.dumps(r['audit'])
    assert '9812345678' not in sent and 'Injection Test' not in sent and '50%' not in sent
    if inj['message']: assert 'guarantee' not in inj['message'].lower() and '50%' not in inj['message']

def test_rules_only_switch():
    leads = c.get('/api/demo', headers=H).json()[:3]
    r = c.post('/api/process', json={'leads': leads, 'rules_only': True}, headers=H).json()
    assert r['mode'] == 'rules_only' and r['audit'] == []

def test_batch_limit():
    leads = c.get('/api/demo', headers=H).json()
    assert c.post('/api/process', json={'leads': leads * 2}, headers=H).status_code == 413
