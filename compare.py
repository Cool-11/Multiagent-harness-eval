"""Offline comparison of the two December InfoOrgBench archives. Never executes imported code."""

import argparse
import csv
import json
from pathlib import Path
import re

PRODUCTS = {'codex': 'Codex', 'dsh': 'DSH', 'pi': 'Pi', 'opencode': 'OpenCode', 'claude': 'Claude Code'}
PILOT = 'infoorgbench-autorubric-2026-12-05'
PAIR = 'infoorg-match-20261207'


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def check_score(score, other):
    for value in (score, other):
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError('Invalid structure score')
    if score != other:
        raise ValueError('Conflicting structure scores')


def checked_run(path, model, batch, expected=None, dimensions=None):
    status = read(path / 'run-status.json')
    result = read(path / 'result.json')
    product = status['product']
    if (status['run_id'] != path.name or product not in PRODUCTS
            or not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9.-]*', model)
            or not re.fullmatch('[a-zA-Z0-9-]+', path.name)
            or result['task'] not in ('Design/mini-001', 'Recap/mini-001')
            or status.get('model_observed') not in (None, model)):
        raise ValueError(f'Identity mismatch in {path.name}')
    score = result['structure_score']
    check_score(score, status['native_score'])
    if expected is not None:
        check_score(score, expected)
    if batch != 'excluded' and (result['valid_output'] is not True or status['valid_output'] is not True
                                or status['official_scorer_exit_code'] != 0):
        raise ValueError(f'No valid result in {path.name}')
    row = dict(run_id=path.name, task=result['task'], product=product, model=model,
               batch=batch, score=score if batch != 'excluded' else None,
               unplaced=result['unplaced'], state=status['adjudication'])
    for index in range(1, 8):
        key = f'D{index}'
        row[key] = (dimensions or {}).get(key, '') if batch != 'excluded' else ''
    return row


def load(experiments):
    pilot = experiments / PILOT
    ledger = read(pilot / '_registry/ledger-20261205.json')['rows']
    by_id = {r['run_id']: r for r in ledger}
    if len(by_id) != len(ledger):
        raise ValueError('Duplicate ledger entries')
    rows = []
    for file in sorted(pilot.glob('infoorgbench-*/runs/*/adjudication.json')):
        path = file.parent
        meta = read(file)
        status = read(path / 'run-status.json')
        record = by_id.pop(path.name, None)
        if meta['run_id'] != path.name or meta['product'] != status['product']:
            raise ValueError(f'Wrong adjudication for {path.name}')
        if record and any(record[k] != meta[k] for k in ('task', 'product', 'model')):
            raise ValueError(f'Ledger disagrees with metadata for {path.name}')
        if record and record['adjudication'] != status['adjudication']:
            raise ValueError(f'Adjudication mismatch for {path.name}')
        signed = (status['human_signoff'] == 'signed' and status['adjudication'] == 'pass'
                  and status['comparison_admission'] == 'included_as_configuration_observation')
        batch = ('signed' if record else 'signed-retry') if signed else 'excluded'
        row = checked_run(path, meta['model'], batch, record['structure_score'] if record else None,
                          record.get('dimensions') if record else None)
        if row['task'] != meta['task']:
            raise ValueError(f'Task mismatch in {path.name}')
        rows.append(row)
    if by_id:
        raise ValueError('Missing ledger runs')
    pair = experiments / PAIR
    for item in read(pair / 'review.json')['runs']:
        ident = item['run_id']
        if not re.fullmatch('[a-zA-Z0-9-]+', ident):
            raise ValueError('Invalid run ID')
        row = checked_run(pair / 'runs' / ident, item['native_context']['model'],
                          'pending', item['native_score'], item['dimension_status'])
        if (row['product'] != item['product'] or row['state'] != 'pending_review'
                or item['adjudication'] != row['state']):
            raise ValueError('Review and execution disagree')
        rows.append(row)
    return rows


def matrix(rows):
    if len({row['run_id'] for row in rows}) != len(rows):
        raise ValueError('Duplicate run')
    columns, values = [], {}
    for row in rows:
        if row['batch'] == 'excluded':
            continue
        col = (row['task'], row['batch'], row['model'])
        if col not in columns:
            columns.append(col)
        key = (row['product'], col)
        if key in values:
            raise ValueError('Multiple observations in a single cell')
        values[key] = f"{row['score']:.6f}"
    return [['Harness'] + [' · '.join(c) for c in columns]] + [
        [name] + [values.get((key, col), '') for col in columns] for key, name in PRODUCTS.items()]


def export(rows, destination):
    table = matrix(rows)
    if not rows:
        raise ValueError('Empty archive')
    destination.mkdir(parents=True)
    fields = list(rows[0])
    details = [fields] + [[r[field] for field in fields] for r in rows]
    for name, data in [('matrix', table), ('observations', details)]:
        with (destination / f'{name}.csv').open('w', encoding='utf-8-sig', newline='') as f:
            csv.writer(f).writerows(data)
    lines = ['# InfoOrgBench 历史结构分（0–1）', '',
             'signed 为首批已签观察，signed-retry 为已签补跑，pending 为待审探索配对。'
             '每个数值只代表一次运行。空格表示无可用观察。', '',
             '无效记录仅保留在 observations.csv。D1–D7 沿用历史标记，待审场次为自动建议。'
             'NA 表示未触发，空白表示未收录。别名相同也不能证明版本相同。', '']
    for i, row in enumerate(table):
        lines.append('| ' + ' | '.join(cell or '—' for cell in row) + ' |')
        if i == 0:
            lines.append('|' + '---|' * len(row))
    lines += ['', '同题配对存在协议、权限和工具差异，不支持稳定性或单一机制归因。'
              '本表未加入 regex-log 的评分器校准。']
    (destination / 'matrix.md').write_text('\n'.join(lines) + '\n', encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('experiments', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    export(load(args.experiments), args.destination)
