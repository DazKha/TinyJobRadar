import os,tempfile,time
os.environ['JOBRADAR_MODE']='demo'
os.environ['JOBRADAR_DB']=tempfile.mktemp(suffix='.db')
from fastapi.testclient import TestClient
from app import app,canonical,store,rows
import pytest

def test_canonical():
    assert canonical('https://EXAMPLE.com/job?id=1&utm_source=x#abc')=='https://example.com/job?id=1'
    with pytest.raises(ValueError):canonical('javascript:alert(1)')

def test_idempotent():
    item={'title':'Engineer','company':'Test','job_url':'https://example.com/unique'}
    assert store([item,item],'demo1')==(1,1)
    assert store([item],'demo2')==(1,0)
    assert len(rows('SELECT * FROM provenance WHERE url=?',(item['job_url'],)))==2

def test_flow():
    with TestClient(app) as c:
        assert c.get('/').status_code==200
        assert c.get('/api/state').json()['mode']=='demo'
        assert c.post('/api/sync').status_code==200
        assert c.post('/api/sync').status_code==409
        for _ in range(40):
            d=c.get('/api/state').json()
            if all(r['status']=='completed' for r in d['runs']):break
            time.sleep(.1)
        assert len(d['jobs'])>=6
        assert all(r['status']=='completed' for r in d['runs'])
        j=d['jobs'][0]; assert c.post('/api/jobs/state',json={'url':j['url'],'saved':True,'applied':False,'is_new':False}).status_code==200
        assert c.post('/api/sync').status_code==200
        for _ in range(40):
            d=c.get('/api/state').json()
            if all(r['status']=='completed' for r in d['runs']):break
            time.sleep(.1)
        assert all(r['status']=='completed' for r in d['runs'])
        assert all(r['added']==0 for r in d['runs'][:3])
        assert next(x for x in d['jobs'] if x['url']==j['url'])['is_new']==0

def test_sse_contract(monkeypatch):
    import app as m, asyncio, httpx
    real=httpx.AsyncClient
    async def handler(req):
        assert req.headers['x-api-key']=='test-key'
        return httpx.Response(200,content='data: {"type":"PROGRESS","purpose":"Next page","runId":"remote-test"}\n\ndata: {"type":"COMPLETE","status":"COMPLETED","resultJson":{"jobs":[],"coverage":"complete"}}\n\n')
    monkeypatch.setattr(m,'KEY','test-key')
    monkeypatch.setattr(m.httpx,'AsyncClient',lambda **kwargs:real(transport=httpx.MockTransport(handler),**kwargs))
    result=asyncio.run(m.agent({'url':'https://example.com/jobs'},{},'test-run'))
    assert result==([], 'complete')

def test_single_source_sync():
    with TestClient(app) as c:
        assert c.get('/api/health').json()['status']=='ok'
        result=c.post('/api/sync?source_id=demo1')
        assert result.status_code==200
        batch=result.json()['batch']
        for _ in range(40):
            r=rows('SELECT * FROM runs WHERE batch=?',(batch,))
            if r[0]['status']=='completed': break
            time.sleep(.1)
        assert len(r)==1 and r[0]['status']=='completed'

def test_invalid_and_missing_fields():
    assert store([{'title':'','company':'X','job_url':'https://example.com/a'}],'demo1')==(0,0)
    assert store([{'title':'Engineer','company':'X','job_url':'https://example.com/missing'}],'demo1')==(1,1)
    assert rows('SELECT posted_at FROM jobs WHERE url=?',('https://example.com/missing',))[0]['posted_at'] is None


@pytest.mark.parametrize('url', [
    'http://127.0.0.1/jobs',
    'http://127.0.0.1./jobs',
    'http://0x7f.0.0.1/jobs',
    'http://[::1]/jobs',
    'https://user@example.com/jobs',
    'https://example.com:8443/jobs',
    'https://unsafe.local/jobs',
    'https://example.com\\@internal.example/jobs',
])
def test_unsafe_url_forms(url):
    with pytest.raises(ValueError):
        canonical(url)


def test_local_origin_and_partial_job_state():
    item = {'title': 'State test', 'company': 'Test', 'job_url': 'https://example.com/state'}
    store([item], 'demo1')
    with TestClient(app) as client:
        assert client.post('/api/sync', headers={'Origin': 'https://outside.example'}).status_code == 403
        assert client.get('/api/state', headers={'Host': 'outside.example'}).status_code == 400
        for name, value in [('saved', True), ('applied', True), ('is_new', False)]:
            response = client.post('/api/jobs/state', json={'url': item['job_url'], name: value})
            assert response.status_code == 200
        row = rows('SELECT * FROM jobs WHERE url=?', (item['job_url'],))[0]
        assert (row['saved'], row['applied'], row['is_new']) == (1, 1, 0)


def test_live_batch_isolates_malformed_source(monkeypatch):
    import json
    import httpx
    import app as module

    real_client = httpx.AsyncClient

    async def handler(request):
        payload = json.loads(request.content)
        assert payload['browser_profile'] == 'lite'
        assert payload['output_schema']['properties']['jobs']['maxItems'] == 20
        successful = payload['url'] == 'https://example.com/jobs'
        run_id = 'remote-ok' if successful else 'remote-bad'
        result = {'jobs': ['malformed', {
            'title': 'Live contract test', 'company': 'Test',
            'job_url': 'https://example.com/sse-contract',
        }], 'coverage': 'complete'} if successful else 'not JSON'
        events = (
            ': heartbeat\n\ndata: [1, 2]\n\n'
            + 'data: ' + json.dumps({'type': 'STARTED', 'run_id': run_id}) + '\n\n'
            + 'data: ' + json.dumps({
                'type': 'COMPLETE', 'status': 'COMPLETED', 'run_id': run_id, 'result': result,
            }) + '\n\n'
        )
        return httpx.Response(200, content=events)

    monkeypatch.setattr(module, 'MODE', 'live')
    monkeypatch.setattr(module, 'KEY', 'mock-secret')
    monkeypatch.setattr(module.httpx, 'AsyncClient', lambda **options: real_client(
        transport=httpx.MockTransport(handler), **options
    ))
    with TestClient(app) as client:
        batch = client.post('/api/sync').json()['batch']
        for _ in range(40):
            results = rows('SELECT * FROM runs WHERE batch=?', (batch,))
            if all(row['finished'] for row in results):
                break
            time.sleep(.05)
        successful = next(row for row in results if row['source_id'] == 'demo1')
        assert (successful['status'], successful['remote_id'], successful['found']) == (
            'partial', 'remote-ok', 1
        )
        assert successful['elapsed_seconds'] is not None
        failures = [row for row in results if row['source_id'] != 'demo1']
        assert len(failures) == 2
        assert all(row['status'] == 'failed' and row['error'] == 'Invalid extraction JSON'
                   and row['remote_id'] == 'remote-bad' for row in failures)
        assert 'mock-secret' not in client.get('/api/state').text
