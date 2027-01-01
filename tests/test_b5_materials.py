"""Synthetic contact pairs and in-memory library revisions only."""
import pytest
from edem_mcp.materials import Contact, _compare_contact, _check_revisions,digest


def compare(values,b='B'):
    pair=Contact(a='A',b=b,restitution=.5,static=.25,rolling=.1)
    return _compare_contact(pair,dict(restitution=values,static_friction={},rolling_friction={}))


@pytest.mark.parametrize('values,b',[({'B~A':.5},'B'),({'A~B':.5,'B~A':.5},'B'),({'A~A':.5},'A')])
def test_unambiguous(values,b):
    row=compare(values,b)
    assert row['actual']['restitution']==.5 and not row['ambiguous']
    assert row['missing']==['static','rolling']


def test_reverse_conflict():
    values={'A~B':.5,'B~A':.7}
    row=compare(values)
    assert row['actual']['restitution'] is None
    assert row['ambiguous']=={'restitution':values}
    assert 'restitution' not in row['missing']


@pytest.mark.parametrize('rev',[0,1,3,True])
def test_bad_sequence(rev):
    row=dict(revision=1,entry={},sha256=digest({}))
    with pytest.raises(Exception,match='版本号'):
        _check_revisions([row,dict(row,revision=rev)])


def test_prior_revision():
    row=dict(revision=1,entry={},sha256=digest({}))
    _check_revisions([row])
    with pytest.raises(Exception,match='摘要'):
        _check_revisions([dict(row,entry={'x':1}),dict(row,revision=2)])
