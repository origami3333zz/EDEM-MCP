"""Synthetic object snapshots only. Never write a deck."""
import pytest
from edem_mcp.objects import Impact, impact


def preview(rows, mapped=True, stable=True, unique=True, cycle=False):
    a, b = 'geometry/4', 'geometry/22'
    def record(display, inbound):
        return dict(native_id=True, display=display, display_unique=True,
                    references={}, inbound=inbound, kind='Physical')
    source = record([('A', {})], ['factory/F'])
    dest = record(rows, [])
    dest.update(native_id=stable, display_unique=unique)
    records = {a: source, b: dest, 'factory/F': dict(inbound=[b] if cycle else [])}
    request = Impact(operation='replace', target=a, replacement=b,
                     mappings={'factory/F': b} if mapped else {})
    result = impact(records, request)
    assert result['publishable'] is False
    return result


@pytest.mark.parametrize('rows,problem', [
    ([], '缺少显示关联'),
    ([('B', {}), ('C', {})], '不唯一'),
    ([('A', {'changed': True})], '共用同一显示记录'),
])
def test_missing_or_ambiguous(rows, problem):
    assert any(problem in s for s in preview(rows)['issues'])


def test_unique_and_mapped():
    result = preview([('B', {})])
    assert not any('显示' in s for s in result['issues'])
    assert not result['unmapped']
    assert result['reference_changes'][0]['status'] == '待原生验证'


def test_risks_reported_together():
    result = preview([('B', {})], mapped=False, stable=False, unique=False, cycle=True)
    assert result['unmapped'] == ['factory/F']
    for risk in ('原生 ID', '未证明', '循环引用', '未确认重新指向'):
        assert any(risk in s for s in result['issues'])
