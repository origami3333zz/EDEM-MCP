import pytest
from edem_mcp.view_export import color,render,ViewExport

def test_log_scale():
    assert color(1.,[1e-300,1e300],True)==color(.5,[0.,1.],False)
    assert color(0.,[1.,10.],True)=='#858585'
    assert color(1e-300,[1e250,1e300],True)==color(0.,[0.,1.],False)

@pytest.mark.parametrize('last',[1.,.5,float('nan')])
def test_bad_clock(last):
    q=[dict(frame=i,actual_s=t,state='full',error_s=0.) for i,t in enumerate([1.,last])]
    with pytest.raises(Exception,match='存盘帧时间'):
        render(None,ViewExport(geometries=['A'],max_error_s=0.),{},q,None)
