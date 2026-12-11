#!/usr/bin/env python3
"""Build a self-contained, provenance-tracked CISEI knowledge plugin ZIP.

Uses only the standard library. Never copies workspace project outputs or
credentials. Run the companion template verification before release.
"""
import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import quote
from zipfile import ZipFile, ZIP_DEFLATED


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/cisei-project-assistant'
SKILL = PLUGIN / 'skills/cisei-create-project'
CONTRACTS = (
    'README.md', 'project-session.md', 'upload-manifest.md', 'operation-outputs.md',
    'scenario.reference.toml', 'scenario.reference.nodes.csv', 'nodes.csv.md',
    'antenna-placements.toml.md', 'antenna-library.yaml.md', 'metric.toml.md',
    'features.json.md', 'feature-extraction.md', 'feature-checkpoint.md',
    'planning-checkpoint.md', 'project-restoration.md', 'project-close.md',
    'project-status.md', 'graph-execution.md', 'cell-execution.md', 'mesh-network.md',
    'mesh-operations.md', 'poles.csv.md', 'attached-equipment.csv.md',
    'extension.toml.md', 'result.json.md', 'local-viewers.md',
)
REPOSITORY = 'https://github.com/ejamhour/network_planner_microservice'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args], text=True).strip()


def relative_link(path, origin):
    import os
    return Path(os.path.relpath(path, origin)).as_posix()


def build(output):
    manifest = json.loads((PLUGIN / 'plugin.json').read_text())
    assert manifest['$schema'] == 'https://agent-plugins.org/schemas/1.0.0/plugin.schema.json'
    assert manifest['name'] == PLUGIN.name
    assert re.fullmatch(r'\d+\.\d+\.\d+', manifest['version'])
    assert len(manifest['extensions']['com.openai']['interface']['shortDescription']) <= 30
    assert (PLUGIN / 'VALIDATION.md').is_file(), 'Record verification scope before packaging'

    copies = {ROOT / 'project-contracts' / name: SKILL / 'references/contracts' / name
              for name in CONTRACTS}
    copies[ROOT / 'client_sdk_v2/README.md'] = SKILL / 'references/sdk/README.md'
    copies[ROOT / 'client_sdk_v2/docs/features.md'] = SKILL / 'references/sdk/docs/features.md'
    sources = []
    for source, target in copies.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text()
        if source.suffix == '.md':
            def rewrite(match):
                link = match.group(1)
                if re.match(r'[A-Za-z]+:', link) or link.startswith('#'):
                    return match.group(0)
                name, mark, anchor = link.partition('#')
                original = (source.parent / name).resolve()
                if original in copies:
                    result = relative_link(copies[original], target.parent)
                elif original.is_relative_to(ROOT):
                    result = REPOSITORY + '/blob/main/' + quote(original.relative_to(ROOT).as_posix())
                else:
                    raise ValueError(f'Unsupported external local link: {source.name}: {link}')
                return '](' + result + (mark + anchor if mark else '') + ')'
            text = re.sub(r'\]\(([^)]+)\)', rewrite, text)
        target.write_text(text)
        sources.append({'source': source.relative_to(ROOT).as_posix(),
                        'sha256': digest(source), 'packaged_path': target.relative_to(PLUGIN).as_posix()})

    assets = SKILL / 'assets/templates'
    metrics = {
        ROOT / 'examples_v2/metrics/lte450_link_margin.toml': [assets / 'lte/metrics/lte450_link_margin.toml'],
        ROOT / 'examples_v2/projects/LTE_hybrid_phase2/metrics/wisun_link_margin.toml': [
            assets / 'wisun/metrics/wisun_link_margin.toml',
            assets / 'hybrid/phase2/metrics/wisun_link_margin.toml'],
    }
    for source, targets in metrics.items():
        for target in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            sources.append({'source': source.relative_to(ROOT).as_posix(), 'sha256': digest(source),
                            'packaged_path': target.relative_to(PLUGIN).as_posix()})
    shutil.copytree(assets / 'lte', assets / 'hybrid/phase1', dirs_exist_ok=True)

    # Check every packaged local Markdown reference, including skill assets.
    for path in PLUGIN.rglob('*.md'):
        for link in re.findall(r'\]\(([^)]+)\)', path.read_text()):
            if re.match(r'[A-Za-z]+:', link) or link.startswith('#'):
                continue
            target = (path.parent / link.split('#')[0]).resolve()
            if not target.is_relative_to(PLUGIN) or not target.exists():
                raise ValueError(f'Broken or escaping package reference: {path}: {link}')

    inventory = []
    forbidden = {'.session.json', '.env', '.outputs', '__pycache__', '.git', '.ipynb_checkpoints'}
    for path in sorted(PLUGIN.rglob('*')):
        if path.is_symlink() or forbidden.intersection(path.relative_to(PLUGIN).parts):
            raise ValueError(f'Private/generated/symlink path in plugin: {path}')
        if path.is_file() and path.name != 'provenance.json':
            data = path.read_bytes()
            if re.search(rb'(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN (?:OPENSSH |RSA |EC )?PRIVATE KEY-----)', data):
                raise ValueError(f'Possible secret in {path}')
            inventory.append({'path': path.relative_to(PLUGIN).as_posix(), 'size': len(data), 'sha256': digest(path)})
    dirty = [item['source'] for item in sources if subprocess.run(
        ['git', '-C', str(ROOT), 'diff', '--quiet', 'HEAD', '--', item['source']],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0
        or subprocess.run(['git', '-C', str(ROOT), 'ls-files', '--error-unmatch', item['source']],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0]
    provenance = {
        'format': 'cisei-project-assistant-provenance', 'version': 1,
        'snapshot_date': date.today().isoformat(), 'plugin_version': manifest['version'],
        'repository': REPOSITORY, 'source_commit': git('rev-parse', 'HEAD'),
        'source_branch': git('branch', '--show-current'),
        'sdk_version': re.search(r'__version__\s*=\s*[\"\x27]([^\"\x27]+)',
            (ROOT / 'client_sdk_v2/src/cisei_planning_sdk_v2/version.py').read_text()).group(1),
        'includes_uncommitted_sources': bool(dirty), 'uncommitted_sources': sorted(set(dirty)),
        'scope': 'Knowledge and synthetic source templates; no bundled service, SDK wheel or MCP tools',
        'source_documents': sources, 'files': inventory,
    }
    (PLUGIN / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.is_relative_to(PLUGIN):
        raise ValueError('Write the archive outside the plugin directory')
    with ZipFile(output, 'w', ZIP_DEFLATED) as archive:
        for path in sorted(PLUGIN.rglob('*')):
            if path.is_file():
                archive.write(path, (Path(PLUGIN.name) / path.relative_to(PLUGIN)).as_posix())
    with ZipFile(output) as archive:
        assert archive.testzip() is None
        expected = {PLUGIN.name + '/' + item['path'] for item in inventory} | {PLUGIN.name + '/provenance.json'}
        assert set(archive.namelist()) == expected
        for item in inventory:
            assert sha256(archive.read(PLUGIN.name + '/' + item['path'])).hexdigest() == item['sha256']
    Path(str(output) + '.sha256').write_text(digest(output) + '  ' + output.name + '\n')
    print(f'Built {output}: {len(inventory)+1} files, {output.stat().st_size} bytes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    version = json.loads((PLUGIN / 'plugin.json').read_text())['version']
    build((args.output or ROOT / f'release/cisei-project-assistant-{version}.zip').resolve())
