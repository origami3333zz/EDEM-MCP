"""Snapshot-only impact previews."""
import pytest
from edem_mcp.objects import Impact, impact


def preview(op, **kw):
    def row(name, *refs):
        return dict(name=name, native_id=False, inbound=list(refs))
    rows = {'material/a': row('A', 'particle/p'), 'material/b': row('B'),
            'material/c': row(' b '), 'particle/p': row('A', 'contact/P'),
            'factory/1/F': row('F'), 'factory/2/F': row('F')}
    target = kw.pop('target', 'material/a')
    result = impact(rows, Impact(operation=op, target=target, **kw))
    assert not result['publishable'] and not result['cross_version_identity_verified']
    return result


@pytest.mark.parametrize('op', ['rename', 'copy'])
def test_conflicts_and_incomplete_sources(op):
    r = preview(op, new_name='  B ')
    assert r['new_name_conflicts'] == ['material/b', 'material/c']
    assert r['source_name_matches'] == ['material/a']
    assert r['unexpanded_sources'] == r['indirect'] == ['contact/P']
    assert r['affected'] == ['particle/p']


def test_unique_copy():
    r = preview('copy', new_name='D')
    assert not r['new_name_conflicts']
    assert not r['bindings']


def test_referenced_delete():
    assert any('悬空' in s for s in preview('delete')['issues'])


def test_same_name_factory():
    r = preview('delete', target='factory/1/F')
    assert len(r['source_name_matches']) == 2
    assert any('源对象同名' in s for s in r['issues'])


def test_mapped_but_ambiguous():
    r = preview('replace', replacement='material/b', mappings={'particle/p':'material/b'})
    assert not r['unmapped']
    assert any('替代对象同名' in s for s in r['issues'])
