"""Edit the owned battlegroup's Director YAML using the Linux host's vi."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def request(launcher, action, **payload):
    raw = subprocess.run(
        ['sh', launcher, 'director-yaml-client'],
        input=json.dumps({'action': action, **payload}),
        text=True, stdout=subprocess.PIPE, check=True,
    )
    result = json.loads(raw.stdout)
    if not result.get('ok'):
        raise ValueError(result.get('error', 'Director settings are unavailable.'))
    return result['data']


def edit(launcher):
    vi = shutil.which('vi')
    if not vi:
        raise ValueError('Install vi on the Ubuntu host or use Edit Director in the portal.')
    snapshot = request(launcher, 'director.yaml.read')
    with tempfile.TemporaryDirectory(prefix='dst-director-') as temp:
        path = Path(temp) / 'director.yaml'
        path.write_text(snapshot['yaml'], encoding='utf-8')
        if subprocess.run([vi, str(path)], check=False).returncode:
            raise ValueError('vi exited without applying changes.')
        if path.stat().st_size > 512 * 1024:
            raise ValueError('The Director YAML is too large.')
        updated = path.read_text(encoding='utf-8')
        if updated == snapshot['yaml']:
            print('Director settings are unchanged.')
            return
        result = request(launcher, 'director.yaml.save', yaml=updated, revision=snapshot['revision'])
        print('Saved. Start or restart the battlegroup to apply.' if result['restartRequired'] else 'Director settings saved.')


if __name__ == '__main__':
    try:
        edit(sys.argv[1])
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from None
