"""Download portable SDK v2 demonstration workspaces without overwriting studies."""
import json
from pathlib import Path, PurePosixPath
from urllib.parse import quote
import requests


def init_workspace(path='planning_workspace', *, base_url=None, features_url='http://features:8080', timeout=300, refresh_notebooks=False):
    root = Path(path).expanduser().resolve()
    for name in ('projects', 'notebooks', 'metrics', 'data', 'antennas'):
        (root / name).mkdir(parents=True, exist_ok=True)
    if base_url is None:
        return root
    url = base_url.rstrip('/') + '/examples/v2'
    response = requests.get(url+'/manifest.json', timeout=timeout)
    response.raise_for_status()
    targets = []
    for name in response.json()['files']:
        if not isinstance(name, str) or not name or '\\' in name or ':' in name:
            raise ValueError('Invalid example path')
        relative = PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts or any(p.startswith('.') for p in relative.parts):
            raise ValueError('Invalid example path')
        target = root.joinpath(*relative.parts)
        if not target.resolve().is_relative_to(root):
            raise ValueError('Example path escapes workspace')
        targets.append((name, target))
    for name, target in targets:
        if target.exists():
            if not (refresh_notebooks and name.startswith('notebooks/') and name.endswith('.ipynb')):
                continue
            import shutil
            from datetime import datetime
            backup = root/'notebook_backups'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')/target.name
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup)
        response = requests.get(url+'/'+quote(name, safe='/'), timeout=timeout, stream=True)
        response.raise_for_status()
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name+'.download')
        try:
            with temporary.open('wb') as stream:
                for chunk in response.iter_content(1024*1024):
                    stream.write(chunk)
            if name.startswith('notebooks/') and name.endswith('.ipynb'):
                notebook = json.loads(temporary.read_text())
                for cell in notebook['cells']:
                    source = ''.join(cell.get('source', []))
                    if cell['cell_type'] == 'code':
                        source = source.replace('/workspaces/network_service/examples_v2', root.as_posix())
                        source = source.replace('http://network-service:8080', base_url.rstrip('/'))
                        cell['outputs'], cell['execution_count'] = [], None
                    cell['source'] = source.splitlines(keepends=True)
                # One context initialization for every distributed notebook.
                notebook['cells'].insert(1, {'cell_type':'code','metadata':{},'execution_count':None,'outputs':[],
                    'source':['from cisei_planning_sdk_v2 import configure_context\n',
                        f'configure_context(network_url={base_url.rstrip(chr(47))!r}, features_url={features_url!r})\n']})
                temporary.write_text(json.dumps(notebook, ensure_ascii=False, indent=1)+'\n')
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return root
