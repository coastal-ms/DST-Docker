"""Stage the shared DST terrain packs when building the Docker portal image."""

import hashlib
import json
import sys
import tempfile
import urllib.request
from pathlib import Path


SOURCE = (
    'https://raw.githubusercontent.com/coastal-ms/DST-DuneServerTool/'
    '931b5e2905257b028bb29ee1e33d47a18233a5a5/app/resources/atlas-tiles/'
)
PACKS = {'shared.dstmap', 'polar.dstmap', *(f'dd-{seed}.dstmap' for seed in range(12))}


def stage_pack(directory, entry):
    name = entry['file']
    expected_size = entry['bytes']
    digest = hashlib.sha256()
    size = 0
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        path = Path(staging) / name
        with urllib.request.urlopen(SOURCE + name, timeout=120) as response, path.open('wb') as output:
            while block := response.read(1024**2):
                size += len(block)
                if size > expected_size:
                    raise ValueError(f'{name} exceeded its expected size.')
                digest.update(block)
                output.write(block)
        if size != expected_size or digest.hexdigest() != entry['sha256']:
            raise ValueError(f'{name} did not match the Atlas manifest.')
        path.replace(directory / name)


def stage(directory):
    entries = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))['files']
    if len(entries) != len(PACKS) or {entry['file'] for entry in entries} != PACKS:
        raise ValueError('The Atlas manifest has an unexpected set of tile packs.')
    for entry in entries:
        stage_pack(directory, entry)


if __name__ == '__main__':
    stage(Path(sys.argv[1]))
