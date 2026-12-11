"""Verify solved demonstration artifacts and create credential-free restore inventories.

Run before building. No compilation, Features extraction or planning is performed.
Only artifacts matching completed SDK delivery receipts can be distributed.
"""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parents[1]
PROJECTS=ROOT/'examples_v2/projects'
REQUIRED=('v2_example_1_lte_planning','v2_example_2_lte_simulation',
          'LTE_hybrid_phase1','LTE_hybrid_phase2','v2_example_4_mesh_basic','v2_e06_agu_redesign')


def digest(path):
    value=sha256()
    with path.open('rb') as stream:
        while chunk:=stream.read(1024*1024): value.update(chunk)
    return path.stat().st_size,value.hexdigest()


def prepare(project):
    checkpoint=json.loads((project/'outputs/planning/checkpoint.json').read_text())
    if checkpoint['boundary'] not in ('solution','mesh_pruned') or not checkpoint.get('execution',{}).get('solution_hash'):
        raise ValueError(f'{project.name}: solved checkpoint required')
    con=sqlite3.connect(f'file:{project/".outputs/delivery.sqlite"}?mode=ro',uri=True)
    try:
        rows=con.execute("SELECT json_extract(response,'$.outputs') FROM operations WHERE complete=1 AND json_extract(response,'$.outputs') IS NOT NULL ORDER BY rowid DESC").fetchall()
    finally: con.close()
    source_id=checkpoint['inputs']['project_id']
    inventories=[json.loads(row[0]) for row in rows if json.loads(row[0])['project_id']==source_id]
    if not inventories: raise ValueError(f'{project.name}: no verified delivery inventory')
    newest=max(inventories,key=lambda x:x['sequence'])
    descriptors={}
    for inv in sorted(inventories,key=lambda x:x['sequence'],reverse=True):
        for row in inv['files']+inv.get('requires',[]):
            if row['path'] not in descriptors:
                path=project/row['path']
                if path.is_file() and digest(path)==(row['size'],row['sha256']): descriptors[row['path']]=row
    for required in ('compiled_scenario.json','result.json','outputs/planning/checkpoint.json','outputs/features/index.json'):
        if required not in descriptors: raise ValueError(f'{project.name}: missing receipt for {required}')
    inventory={**newest,'files':list(descriptors.values()),'requires':[]}
    out=project/'restore-inventory.json'
    out.write_text(json.dumps({'version':1,'inventory':inventory},separators=(',',':'))+'\n')
    out.chmod(0o644)
    print(f'{project.name}: {checkpoint["boundary"]}; {len(descriptors)} verified artifacts')


if __name__=='__main__':
    for name in REQUIRED: prepare(PROJECTS/name)
