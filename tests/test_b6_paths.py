import pytest
from edem_mcp.decks import _unicode_reference

@pytest.mark.parametrize('codec',['utf-8','utf-16-le','utf-16-be'])
@pytest.mark.parametrize('path',[r'D:\工程\外部数据',r'\\工作站\共享',r'参考面.stl'])
def test_unicode(codec,path):
    assert _unicode_reference(b'='+path.encode(codec))


def test_not_a_drive():
    assert not _unicode_reference(r'XD:\工程\数据'.encode())

def test_cross_block():
    assert _unicode_reference(b' '*(256*1024-2)+'试验.csv'.encode())

def test_unrelated():
    assert not _unicode_reference('粒子 直径 1.0 mm'.encode('utf-16-le'))
