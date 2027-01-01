import itertools
import pytest
from edem_mcp.field_checks import FieldAudit,flow_field

@pytest.mark.parametrize('tetra',[True,False])
def test_time(tetra):
    xyz=[list(v) for v in itertools.product([0.,1.],repeat=3)]
    points=[dict(time_s=t,position_m=p,velocity_m_s=[t,0.,0.]) for t in (.3,.4,.8) for p in xyz]
    s=FieldAudit(kind='flow_field',frame='world',domain_m=[xyz[0],xyz[-1]],points=points,
                 probes_m=[[.1,.1,.1]],times_s=[.2,.35,.5,.8,.9],max_gap_s=.1,
                 tetrahedra=[[0,1,2,4]] if tetra else None)
    rows,r=flow_field(s)
    assert [x['covered'] for x in rows]==[False,True,False,True,False]
    assert rows[1]['probe_velocity_m_s'][0][0]==pytest.approx(.35)
    assert r['unmapped']==3
