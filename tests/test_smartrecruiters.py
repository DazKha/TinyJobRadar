import json
from datetime import datetime, timezone
import pytest
from providers.smartrecruiters import (Posting, PostingList, company_identifier, decode_fetch_json,
    discover_postings, fetch_posting_detail, metadata_candidate, posting_detail_to_job,
    TinyFetchJsonUnavailable, SourceAccessError, _direct_json)


def test_tinyfetch_document_tree_decodes_and_validates():
    record = {'id': '123', 'name': 'Engineer', 'company': {'identifier': 'BoschGroup'}, 'releasedDate': '2026-12-04T02:02:41Z'}
    payload = {'offset': 0, 'limit': 10, 'totalFound': 1, 'content': [record]}
    page = {'text': {'type': 'document', 'children': [{'type': 'code', 'text': json.dumps(payload)}]}}
    assert PostingList.model_validate(decode_fetch_json(page)).content[0].id == '123'
    assert company_identifier('https://jobs.smartrecruiters.com/BoschGroup') == 'BoschGroup'


def test_ambiguous_or_invalid_data_is_rejected():
    with pytest.raises(ValueError):
        decode_fetch_json({'text': {'type': 'document', 'children': [{'text': '{"a":1}'}, {'text': '{"b":2}'}]}})
    with pytest.raises(ValueError):
        PostingList.model_validate({'offset': 0, 'limit': 10, 'totalFound': 1, 'content': [{}]})
    assert company_identifier('https://evil.example/BoschGroup') is None


def test_tinyfetch_rendered_smartrecruiters_json_is_not_mistaken_for_raw_json():
    page = {'format':'json','text':{'type':'document','children':[
        {'type':'paragraph','text':'Responsibilities'},
        {'type':'paragraph','text':'Build software for Bosch.'},
    ]}}
    with pytest.raises(TinyFetchJsonUnavailable, match='rendered JSON endpoint'):
        decode_fetch_json(page)


def test_metadata_filters_date_location_seniority_and_maps_candidate():
    p=Posting.model_validate({'id':'REQ-1','name':'AI Engineer Intern','company':{'identifier':'BoschGroup'},
        'releasedDate':'2026-12-04T02:00:00Z','location':{'fullLocation':'Ho Chi Minh, Vietnam'},
        'typeOfEmployment':{'label':'Full-time'},'experienceLevel':{'label':'Internship'}})
    src={'id':'s1','url':'https://jobs.smartrecruiters.com/BoschGroup'}
    prefs={'roles':['AI Engineer'],'desired_work':'Build LLM systems','location':['Ho Chi Minh City','HCMC'],
        'seniority':['Intern','Junior'],'employment_type':['Internship','Full-time']}
    c=metadata_candidate(p,src,prefs,datetime(2026,12,5,tzinfo=timezone.utc),30)
    assert c and c['smartrecruiters']['id']=='REQ-1'
    assert c['canonical_url'].endswith('/REQ-1')
    assert metadata_candidate(p,src,{**prefs,'location':['Hanoi']},datetime(2026,12,5,tzinfo=timezone.utc),30) is None
    assert metadata_candidate(p,src,prefs,datetime(2026,12,5,tzinfo=timezone.utc),0) is None


def test_employment_filter_is_symmetric_for_internship_and_full_time():
    p=Posting.model_validate({'id':'REQ-2','name':'Backend Engineer','company':{'identifier':'BoschGroup'},
        'releasedDate':'2026-12-04T02:00:00Z','location':{'fullLocation':'Ho Chi Minh, Vietnam'},
        'typeOfEmployment':{'label':'Full-time'}})
    src={'id':'s1','url':'https://jobs.smartrecruiters.com/BoschGroup'}
    prefs={'roles':['Backend Engineer'],'desired_work':'Build Python APIs','location':['HCMC'],
        'seniority':['Junior'],'employment_type':['Internship']}
    assert metadata_candidate(p,src,prefs,datetime(2026,12,5,tzinfo=timezone.utc),30) is None
    internship=Posting.model_validate({**p.model_dump(),'typeOfEmployment':{'label':'Internship'}})
    candidate=metadata_candidate(internship,src,prefs,datetime(2026,12,5,tzinfo=timezone.utc),30)
    assert candidate and candidate['smartrecruiters']['employment_type']=='Internship'


def test_detail_requires_both_substantive_sections_and_maps_release_identity():
    long='Build and maintain backend services and AI systems. ' * 12
    record={'id':'7440001','name':'AI Engineer Intern','company':{'identifier':'BoschGroup','name':'Bosch Group'},
      'releasedDate':'2026-12-04T02:00:00Z','postingUrl':'https://jobs.smartrecruiters.com/BoschGroup/7440001',
      'location':{'fullLocation':'Ho Chi Minh, , Vietnam'},'typeOfEmployment':{'label':'Full-time'},
      'jobAd':{'sections':{'jobDescription':{'text':long},'qualifications':{'text':long}}}}
    job=posting_detail_to_job(record,'BoschGroup')
    assert job['posted_at'].isoformat()=='2026-12-04'
    assert job['posted_at_source']=='smartrecruiters_released_date'
    assert job['external_namespace']=='smartrecruiters.com:boschgroup'
    assert job['external_id']=='7440001'
    assert job['location']=='Ho Chi Minh, Vietnam'
    assert 'Responsibilities' in job['description'] and 'Qualifications' in job['description']
    with pytest.raises(ValueError):
        posting_detail_to_job({**record,'company':{'identifier':'Other','name':'Other'}},'BoschGroup')


def test_listing_paginates_to_reported_total_and_filters_metadata():
    class Fake:
      def __init__(self): self.offsets=[]
      async def fetch(self,urls,**kwargs):
        from urllib.parse import parse_qs,urlsplit
        q=parse_qs(urlsplit(urls[0]).query); offset=int(q['offset'][0]); self.offsets.append(offset)
        items=[] if offset>=3 else [{'id':str(offset+i),'name':'AI Engineer Intern','company':{'identifier':'BoschGroup'},
          'releasedDate':'2026-12-04T02:00:00Z','location':{'fullLocation':'Ho Chi Minh, Vietnam'},
          'typeOfEmployment':{'label':'Full-time'},'experienceLevel':{'label':'Internship'}} for i in range(min(2,3-offset))]
        payload={'offset':offset,'limit':2,'totalFound':3,'content':items}
        return {'results':[{'text':{'type':'document','children':[{'type':'code','text':json.dumps(payload)}]}}]}
    # A small-page override exercises pagination without changing the production page size.
    import asyncio
    from unittest.mock import patch
    from providers import smartrecruiters
    fake=Fake()
    src={'id':'s1','url':'https://jobs.smartrecruiters.com/BoschGroup'}
    prefs={'roles':['AI Engineer'],'desired_work':'Build AI systems','location':['HCMC'],'seniority':['Intern'], 'employment_type':['Internship']}
    with patch.object(smartrecruiters,'PAGE_SIZE',2,create=True):
      candidates,metrics=asyncio.run(discover_postings(src,prefs,fake,30))
    assert fake.offsets==[0,2]
    assert metrics['inventory_reported']==3 and metrics['records_retrieved']==3
    assert metrics['metadata_candidates']==3


def test_incomplete_pagination_is_not_reported_as_success():
    class Truncated:
      async def fetch(self,urls,**kwargs):
        from urllib.parse import parse_qs,urlsplit
        offset=int(parse_qs(urlsplit(urls[0]).query)['offset'][0])
        payload={'offset':offset,'limit':2,'totalFound':3,'content':[] if offset else [
          {'id':'1','name':'AI Engineer Intern','company':{'identifier':'BoschGroup'},
           'releasedDate':'2026-12-04T02:00:00Z','location':{'fullLocation':'Ho Chi Minh, Vietnam'},
           'typeOfEmployment':{'label':'Internship'}}]}
        return {'results':[{'text':{'type':'document','children':[{'type':'code','text':json.dumps(payload)}]}}]}
    import asyncio
    from unittest.mock import patch
    from providers import smartrecruiters
    src={'id':'s1','url':'https://jobs.smartrecruiters.com/BoschGroup'}
    prefs={'roles':['AI Engineer'],'desired_work':'Build LLM systems','location':['HCMC'],'seniority':['Intern'], 'employment_type':['Internship']}
    with patch.object(smartrecruiters,'PAGE_SIZE',2,create=True):
      with pytest.raises(ValueError,match='stopped at 1 before reported total 3'):
        asyncio.run(discover_postings(src,prefs,Truncated(),30))


def test_listing_uses_one_tinyfetch_probe_then_remembers_structured_api_route(monkeypatch):
    class FlatteningTinyFish:
      def __init__(self): self.calls=0
      async def fetch(self,urls,**kwargs):
        self.calls+=1
        return {'results':[{'text':{'type':'document','children':[{'type':'paragraph','text':'209 postings'}]}}]}
    records=[{'id':str(i),'name':'AI Engineer Intern','company':{'identifier':'BoschGroup'},
        'releasedDate':'2026-12-04T02:00:00Z','location':{'fullLocation':'Ho Chi Minh, Vietnam'},
        'typeOfEmployment':{'label':'Full-time'},'experienceLevel':{'label':'Internship'}} for i in range(3)]
    async def direct(url):
        from urllib.parse import parse_qs,urlsplit
        query=parse_qs(urlsplit(url).query); offset=int(query['offset'][0]); limit=int(query['limit'][0])
        return {'offset':offset,'limit':limit,'totalFound':3,'content':records[offset:offset+limit]}
    monkeypatch.setattr('providers.smartrecruiters._direct_json',direct)
    monkeypatch.setattr('providers.smartrecruiters.PAGE_SIZE',2)
    import asyncio
    tinyfish=FlatteningTinyFish()
    src={'id':'s1','url':'https://jobs.smartrecruiters.com/BoschGroup'}
    prefs={'roles':['AI Engineer'],'desired_work':'Build LLM systems','location':['HCMC'],
      'seniority':['Intern'],'employment_type':['Internship']}
    candidates,metrics=asyncio.run(discover_postings(src,prefs,tinyfish,30))
    assert tinyfish.calls==1
    assert metrics['inventory_reported']==3 and metrics['records_retrieved']==3
    assert metrics['tinyfetch_attempts']==1 and metrics['tinyfetch_rendered_pages']==1
    assert metrics['direct_api_pages']==2 and metrics['acquisition_method']=='smartrecruiters_public_api'
    assert all(c['smartrecruiters']['acquisition_method']=='smartrecruiters_public_api' for c in candidates)


def test_cached_structured_detail_uses_public_api_without_tinyfetch(monkeypatch):
    import asyncio
    record={'id':'7440001','name':'AI Engineer Intern','company':{'identifier':'BoschGroup','name':'Bosch Group'},
      'releasedDate':'2026-12-04T02:00:00Z','postingUrl':'https://jobs.smartrecruiters.com/BoschGroup/7440001',
      'location':{'fullLocation':'Ho Chi Minh, Vietnam'},'typeOfEmployment':{'label':'Full-time'},
      'jobAd':{'sections':{'jobDescription':{'text':'Build and maintain backend services and AI systems. '*12},
        'qualifications':{'text':'Experience with Python, APIs, and software engineering. '*12}}}}
    async def direct(url): return record
    monkeypatch.setattr('providers.smartrecruiters._direct_json',direct)
    class NeverTinyFish:
      async def fetch(self,*args,**kwargs): raise AssertionError('known rendered-JSON route must not repeat TinyFetch')
    candidate={'smartrecruiters':{'company':'BoschGroup','id':'7440001','releasedDate':'2026-12-04T02:00:00+00:00',
      'acquisition_method':'smartrecruiters_public_api'}}
    details,acquisition=asyncio.run(fetch_posting_detail(candidate,NeverTinyFish()))
    assert details['external_id']=='7440001'
    assert acquisition['tinyfetch_attempts']==0 and acquisition['direct_api_requests']==1


def test_terminal_source_access_health_skips_future_provider_calls(isolated_db):
    import asyncio
    from datetime import datetime, timezone
    from db import connect
    from services.sync import refresh
    stamp=datetime.now(timezone.utc).isoformat()
    with connect() as conn:
      conn.execute("INSERT INTO sources(id,name,url,source_type,enabled,health,last_error,created_at,updated_at) VALUES('blocked','Blocked source','https://jobs.smartrecruiters.com/Blocked','company',1,'blocked','access_denied',?,?)",(stamp,stamp))

    summary=asyncio.run(refresh())

    assert summary['source_results'][0]['status']=='blocked'
    assert summary['provider_usage']['tinyfetch_urls']==0
    assert summary['provider_usage']['jev_evaluations']==0


def test_detail_access_denial_is_saved_as_terminal_source_health(isolated_db,monkeypatch):
    import asyncio
    from datetime import datetime,timezone
    from db import connect
    from services.sync import refresh
    stamp=datetime.now(timezone.utc).isoformat()
    with connect() as conn:
      conn.execute("INSERT INTO sources(id,name,url,source_type,enabled,health,created_at,updated_at) VALUES('s1','Bosch','https://jobs.smartrecruiters.com/BoschGroup','company',1,'unchecked',?,?)",(stamp,stamp))
    candidate={'canonical_url':'https://jobs.smartrecruiters.com/BoschGroup/REQ-1','original_url':'https://jobs.smartrecruiters.com/BoschGroup/REQ-1',
      'title':'AI Engineer Intern','snippet':'HCMC Internship','source_ids':['s1'],'query_classes':['smartrecruiters_structured'],
      'query_classes_by_source':{'s1':['smartrecruiters_structured']},'smartrecruiters':{'company':'BoschGroup','id':'REQ-1',
        'releasedDate':'2026-12-04T02:00:00+00:00','acquisition_method':'smartrecruiters_public_api'}}
    async def discover(*args,**kwargs):
      return [candidate],{'inventory_reported':1,'records_retrieved':1,'metadata_candidates':1,'pages':1,
        'acquisition_method':'smartrecruiters_public_api','tinyfetch_attempts':0,'direct_api_pages':1}
    async def denied(*args,**kwargs): raise SourceAccessError('access_denied','public endpoint returned 403')
    monkeypatch.setattr('services.sync.discover_postings',discover)
    monkeypatch.setattr('services.sync.fetch_posting_detail',denied)

    summary=asyncio.run(refresh())

    assert summary['source_results'][0]['status']=='blocked'
    with connect() as conn:
      row=conn.execute("SELECT health,last_error FROM sources WHERE id='s1'").fetchone()
    assert row['health']=='blocked' and 'access_denied' in row['last_error']


def test_individual_smartrecruiters_404_marks_vacancy_unavailable_not_source_blocked(isolated_db,monkeypatch):
    import asyncio
    from datetime import datetime,timezone
    from db import connect
    from services.sync import refresh
    stamp=datetime.now(timezone.utc).isoformat()
    with connect() as conn:
      conn.execute("INSERT INTO sources(id,name,url,source_type,enabled,health,created_at,updated_at) VALUES('s404','Bosch','https://jobs.smartrecruiters.com/BoschGroup','company',1,'unchecked',?,?)",(stamp,stamp))
    candidate={'canonical_url':'https://jobs.smartrecruiters.com/BoschGroup/REQ-404','original_url':'https://jobs.smartrecruiters.com/BoschGroup/REQ-404',
      'title':'AI Engineer Intern','snippet':'HCMC Internship','source_ids':['s404'],'query_classes':['smartrecruiters_structured'],
      'query_classes_by_source':{'s404':['smartrecruiters_structured']},'smartrecruiters':{'company':'BoschGroup','id':'REQ-404',
        'releasedDate':datetime.now(timezone.utc).isoformat(),'acquisition_method':'smartrecruiters_public_api'}}
    async def discover(*args,**kwargs):
      return [candidate],{'inventory_reported':1,'records_retrieved':1,'metadata_candidates':1,'pages':1,
        'acquisition_method':'smartrecruiters_public_api','tinyfetch_attempts':0,'direct_api_pages':1}
    async def missing(*args,**kwargs):
      raise SourceAccessError('vacancy_not_found','the individual posting returned HTTP 404')
    monkeypatch.setattr('services.sync.discover_postings',discover)
    monkeypatch.setattr('services.sync.fetch_posting_detail',missing)
    result=asyncio.run(refresh())
    with connect() as conn:
      source=conn.execute("SELECT health,access_restricted,failure_category FROM sources WHERE id='s404'").fetchone()
      queued=conn.execute("SELECT status FROM candidates WHERE canonical_url=?",(candidate['canonical_url'],)).fetchone()
    assert result['source_results'][0]['status']=='partial'
    assert source['health']=='partial' and source['access_restricted']==0
    assert queued['status']=='possibly_unavailable'


def test_direct_api_distinguishes_terminal_access_from_transient_failure(monkeypatch):
    import asyncio
    import httpx
    from unittest.mock import patch
    from providers import smartrecruiters
    status={'value':403}
    class Response:
      def __init__(self,code): self.status_code=code
      def raise_for_status(self):
        if self.status_code>=400:
          request=httpx.Request('GET','https://api.smartrecruiters.com/test')
          raise httpx.HTTPStatusError('request failed',request=request,response=httpx.Response(self.status_code,request=request))
      def json(self): return {'ok':True}
    class Client:
      async def __aenter__(self): return self
      async def __aexit__(self,*args): return None
      async def get(self,*args,**kwargs): return Response(status['value'])
    monkeypatch.setattr(smartrecruiters.httpx,'AsyncClient',lambda **kwargs:Client())
    url='https://api.smartrecruitters.com/v1/companies/BoschGroup/postings'
    # The safe-host guard rejects the misspelled/foreign host before any request.
    with pytest.raises(ValueError,match='URL validation'):
      asyncio.run(_direct_json(url))
    url='https://api.smartrecruiters.com/v1/companies/BoschGroup/postings'
    with pytest.raises(SourceAccessError) as blocked:
      asyncio.run(_direct_json(url))
    assert blocked.value.code=='access_denied'
    status['value']=503
    with pytest.raises(httpx.HTTPStatusError):
      asyncio.run(_direct_json(url))
