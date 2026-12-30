"""Executed only in the disposable verifier, with a verified read-only package."""
import json
from pathlib import Path
import runpy

task = 'Recap/mini-002'
runner = runpy.run_path('/package/benchmark/run_task.py')
records = json.loads(Path('/package/benchmark/inputs/reference/' + task + '.json').read_text())['records']
other = next(r['path'] for r in records if r['path'][0] != records[0]['path'][0])
rows = []
for sample in ('reference', 'misplaced', 'missing'):
    run = Path('/tmp') / sample
    runner['prepare_one'](task, run, verbose=False)
    work = run / 'workspace'
    for i, record in enumerate(records):
        if sample == 'missing' and i == 0:
            continue
        path = other if sample == 'misplaced' and i == 0 else record['path']
        target = work.joinpath(*path)
        target.mkdir(parents=True, exist_ok=True)
        src = work / 'inbox' / (record['id'] + '.txt')
        src.rename(target / src.name)
    if sample == 'missing':
        # The record is absent from the evaluated workspace, not just unplaced.
        src = work / 'inbox' / (records[0]['id'] + '.txt')
        src.rename(run / src.name)
    result = runner['score_one'](run, verbose=False)
    valid = result['valid_output']
    if not valid and (sample != 'missing' or result['problems'] != ['missing record: ' + records[0]['id']]):
        raise ValueError('Unexpected inventory error')
    rows.append(dict(sample=sample, valid=valid, exact=result.get('exact_tree', False),
                     score=result['structure_score'] if valid else None,
                     upstream_score=result['structure_score'], records=len(records)))
if Path('/submission').is_dir():
    run = Path('/tmp/user')
    runner['prepare_one'](task, run, verbose=False)
    # Keep only the trusted inventory from prepare_one.
    (run / 'workspace').rename(run / 'original')
    (run / 'workspace').symlink_to('/submission', target_is_directory=True)
    result = runner['score_one'](run, verbose=False)
    valid = result['valid_output']
    rows.append(dict(sample='submission', valid=valid, exact=result.get('exact_tree', False),
                     score=result['structure_score'] if valid else None,
                     upstream_score=result['structure_score'], problems=len(result['problems']),
                     unplaced=result.get('unplaced')))
print(json.dumps(rows))
