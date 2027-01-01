import pytest
from edem_mcp.checkpoints import ResumeTrace, audit_resume, digest


def frame(t,n=10,change=None):
    return dict(frame=1,time_s=t,particles=n,event_delta=change)


def check(*rows,fp='sample'):
    t=ResumeTrace(fingerprint=digest('sample'),checkpoint=frame(.2),
                  resumed=list(rows),max_gap_s=.1)
    return audit_resume(t,fp)


def test_endpoint_and_events():
    r=check(frame(.2),frame(.3,12,2),frame(.4,11,-1))
    assert r['status']=='consistent' and r['checked_intervals']==2
    assert r['repeated_endpoint'] and not r['native_verified']
    assert check(frame(.2))['status']=='insufficient'


@pytest.mark.parametrize('row,reason',[
    (frame(.3),'duplicate_time'),(frame(.29),'time_reversal'),
    (frame(.5),'time_gap'),(frame(.4,11),'unexplained_count_change'),
    (frame(.4,10,-1),'event_count_mismatch')])
def test_first_error(row,reason):
    r=check(frame(.3),row,frame(.1))
    assert r['first_anomaly']['index']==1
    assert r['first_anomaly']['reason']==reason


def test_wrong_fingerprint():
    with pytest.raises(Exception,match='摘要'):
        check(frame(.3),fp='other')
