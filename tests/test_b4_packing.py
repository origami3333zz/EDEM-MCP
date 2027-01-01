import pytest
from edem_mcp.packing import solid_bounds


box=[[0.,0.,0.],[1.,1.,1.]]


def report(x,y,periodic=(),extra=()):
    return solid_bounds([(['p',1],[x,.5,.5],.1),(['p',2],[y,.5,.5],.1),
                         *extra],box,12,periodic)


@pytest.mark.parametrize('x,y,axes',[(.1,.3,()),(.1,.9,['x']),(.05,.85,['x'])])
def test_tangent(x,y,axes):
    r=report(x,y,axes)
    assert r['overlapping_pairs']==0 and r['borderline_pairs']==1
    assert r['peak_overlap_m']==0.


def test_images_count_once():
    assert report(.05,.95)['overlapping_pairs']==0
    r=report(.05,.95,['x'])
    assert r['overlapping_pairs']==1 and r['borderline_pairs']==0
    assert r['peak_overlap_m']==pytest.approx(.1)


def test_multisphere_confirmed_takes_precedence():
    r=report(.1,.3,extra=[(['p',1],[.15,.5,.5],.1)])
    assert r['overlapping_pairs']==1 and r['borderline_pairs']==0
    assert r['peak_overlap_m']==pytest.approx(.05)


def test_small_real_overlap_and_gap():
    assert report(.1,.3-1e-10)['overlapping_pairs']==1
    r=report(.1,.3+1e-10)
    assert not r['borderline_pairs'] and not r['overlapping_pairs']
