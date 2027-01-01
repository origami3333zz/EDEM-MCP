import io
import pytest
from edem_mcp.workspace import Derivation,_audit_sampling

class Sink:
    def open(self,*a,**kw):return io.StringIO()

def run(*patches):
    d=Derivation(frame=2,factory_history='keep',time='keep',random_state='keep',custom_properties='keep')
    rows=[dict(dict(time_s=float(i),frame=2,state='full',particles={'p':1},fields={'ParticleTypes/p/ids':[1]},
                    missing_or_wrong_size=[]),**p) for i,p in enumerate(patches)]
    return _audit_sampling(rows,[],None,Sink(),{},d,{})

def test_candidate():
    r=run({})
    assert not r['written'] and not r['restart_verified']

@pytest.mark.parametrize('bad',[dict(state='partial'),dict(fields={}),dict(particles={'p':None}),
                                dict(missing_or_wrong_size=None),dict(missing_or_wrong_size=['id'])])
def test_incomplete(bad):
    with pytest.raises(Exception,match='全量候选'):
        run(bad)

def test_ambiguous():
    with pytest.raises(Exception,match='不唯一'):
        run({},{})
