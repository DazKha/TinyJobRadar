from benchmark import normalized,score,Links

def test_score():
    truth=normalized(['https://example.com/jobs/1','https://example.com/jobs/2'])
    pred=normalized(['https://example.com/jobs/1?utm_source=x','https://example.com/jobs/3'])
    assert score(pred,truth)==dict(found=2,correct=1,precision=.5,recall=.5)

def test_empty_and_links():
    assert score(set(),{'x'})['recall']==0
    assert score(set(),set())['precision'] is None
    p=Links();p.feed('<a href="/jobs/1">Job</a><a>No URL</a>');assert p.links==['/jobs/1']
