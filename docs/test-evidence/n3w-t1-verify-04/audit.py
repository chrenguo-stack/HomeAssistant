"""[GPT] Cross-check immutable D against C, the baseline ledger and its own claims."""
import json
import re
import subprocess
from collections import Counter
from pathlib import PurePosixPath
from posixpath import normpath

D = '8969e5998e52eb9b57f78d044e8c5fd7403b32d5'
C = 'ded732f921ac992e6a3686ae464fba1df9fb4acf'
base = '03bd06e131bcfe7e6270e4e8ef41e971c0316b42'
ledger = 'docs/test-evidence/index.jsonl'
report = 'docs/test-evidence/n3w-t1-fix-d/ACCEPTANCE_AND_LIVE_HANDOFF.md'
registry = 'docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md'


def git(*args):
    return subprocess.check_output(['git', *args], text=True)


def records(ref):
    rows = [json.loads(s) for s in git('show', ref + ':' + ledger).splitlines()]
    data = {r['id']: r for r in rows}
    assert len(data) == len(rows)
    return data


assert git('rev-parse', D + '^').strip() == C
assert set(git('diff', '--name-only', C, D).splitlines()) == {ledger, report, registry}
old, c, d = map(records, [base, C, D])
assert len(c) == 421 and len(d) == 422
assert all(d[k] == v for k, v in c.items())
for i in range(14, 56):
    key = f'EV-20261222-{i:03d}'
    assert old[key] == d[key]
print('C/D 421/422, historical records unchanged 42/42')
fix = [d[f'EV-20261223-{i:03d}'] for i in range(2, 7)]
for row in fix:
    git('merge-base', '--is-ancestor', row['commit_sha'], C)
    assert row['test_layer'] == 'contract'
assert fix[-1]['commit_sha'] == C and fix[-1]['detail_doc'] == report
keys = {f'KF-{i}' for i in range(189, 202)}
assert keys == set(fix[-1]['kf_refs']) == set.union(*(set(r['kf_refs']) for r in fix[:-1]))
table = [line.split('|') for line in git('show', D + ':' + report).splitlines()
         if line.startswith('| `KF-')]
assert len(table) == 13
status = {}
for fields in table:
    k, p, state = (fields[i].strip(' `') for i in (1, 2, 6))
    status[k] = p, state
    for short in re.findall(r'`(?:EV-20261223-)?(00[2-6])`',fields[5]):
        assert k in d['EV-20261223-' + short]['kf_refs']
assert set(status) == keys
entries = git('show', D + ':' + registry).splitlines()[:17]
refs = set()
for line in entries:
    if not line.startswith('- KF-'):
        continue
    k = line[2:8]
    p, state = status[k]
    assert p in line and state.removesuffix('（保留边界）').replace('（待随实机合拢）','待实机合拢').replace('）','') in line, (k, p, state, line)
    link = re.search(r'\]\(([^)]+)\)',line)[1]
    git('cat-file', '-e', D + ':' + normpath(str(PurePosixPath(registry).parent / link)))
    for suffix in line.split(' · ')[-1].split('、'):
        row = d['EV-20261222-' + suffix]
        if k not in row['kf_refs']:
            print('indirect reference', k, suffix, row['kf_refs'])
    refs.add(k)
assert refs == keys
print('13 registry links and statuses', Counter(v[1] for v in status.values()))
print('PASS for provenance only')
