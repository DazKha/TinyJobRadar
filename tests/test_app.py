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


def test_live_generic_source_uses_search_and_fetch_without_agent(monkeypatch):
    import json
    import httpx
    import app as module

    real_client = httpx.AsyncClient
    endpoints = []

    async def handler(request):
        endpoints.append(request.url.host)
        if request.url.host == 'api.search.tinyfish.ai':
            assert request.url.params['location'] == 'VN'
            assert request.url.params['language'] == 'en'
            return httpx.Response(200, json={'results': [{'title': 'AI Engineer Intern', 'url': 'https://career.vng.com.vn/en/job/ai-intern'}]})
        if request.url.host == 'career.vng.com.vn':
            return httpx.Response(200, text='<script type="application/ld+json">{"@type":"JobPosting","datePosted":"2026-12-02"}</script>')
        assert request.url.host == 'api.fetch.tinyfish.ai'
        payload = json.loads(request.content)
        assert len(payload['urls']) <= 10 and payload['format'] == 'markdown'
        return httpx.Response(200, json={'results': [{
            'url': url, 'title': 'AI Engineer Intern', 'company': 'Test',
            'location': 'Ho Chi Minh City', 'markdown': 'AI Engineer Intern\nBuild Python services.',
            'links': [], 'iframe_links': [],
        } for url in payload['urls']], 'errors': []})

    monkeypatch.setattr(module, 'MODE', 'live')
    monkeypatch.setattr(module, 'KEY', 'mock-secret')
    monkeypatch.setattr(module, 'JEV_KEY', '')
    monkeypatch.setattr(module, 'DEEPSEEK_KEY', '')
    monkeypatch.setattr(module.httpx, 'AsyncClient', lambda **options: real_client(
        transport=httpx.MockTransport(handler), **options
    ))
    with module.db() as connection:
        connection.execute("INSERT OR REPLACE INTO sources(id,name,url,kind,active,blocked) VALUES('vng-live-test','VNG','https://career.vng.com.vn/en/job-search','company',1,0)")
    with TestClient(app) as client:
        batch = client.post('/api/sync?source_id=vng-live-test').json()['batch']
        for _ in range(40):
            results = rows('SELECT * FROM runs WHERE batch=?', (batch,))
            if all(row['finished'] for row in results):
                break
            time.sleep(.05)
        assert len(results) == 1
        assert all(row['status'] == 'completed' and row['remote_id'] is None for row in results)
        assert all(row['discovered_urls'] == 1 and row['fetched_urls'] == 1 for row in results)
        assert 'agent.tinyfish.ai' not in endpoints
        assert endpoints.count('api.search.tinyfish.ai') == 2
        assert 'mock-secret' not in client.get('/api/state').text
