import pytest
from edem_mcp.research import MapLoads,loads

def run(times,**kw):
    origin=[0.,0.,0.]
    r=dict(face_id=1,centroid_m=[1.,0.,0.],force_N=[0.,1.,0.],couple_Nm=origin)
    return loads(MapLoads(kind='loads',frame='world',origin_m=origin,tolerance_m=2.,
       inputs=[dict(r,time_s=t) for t in times],targets=[dict(face_id=3,centroid_m=origin)],**kw))[1]

def test_missing_step():
    r=run([0.,2.],expected_face_ids=[1],expected_times_s=[0.,1.,2.])
    assert r['declared_coverage']['missing_time_face_first50']==[(1.,1)]
    assert not r['complete_mapping']

def test_balance():
    r=run([0.,1.],expected_face_ids=[1],expected_times_s=[0.,1.])
    assert r['complete_mapping'] and not r['receiver_verified']
    assert r['conservation'][0]['residual_Nm']==[0.,0.,0.]
    assert run([0.])['declared_coverage'] is None

@pytest.mark.parametrize('kwargs',[dict(expected_face_ids=[1]),
    dict(expected_face_ids=[2],expected_times_s=[0.]),dict(expected_face_ids=[1],expected_times_s=[0.,0.])])
def test_invalid(kwargs):
    with pytest.raises(Exception,match='预期'):
        run([0.],**kwargs)
