"""Run the bundled Atlas viewer on Linux with the native read-only SQL adapter."""
import hashlib
import fcntl
import json
import os
from pathlib import Path
import runpy
import shutil
import sys

APP=Path('/opt/dst/app')
DATA=Path('/data/state/DuneServer/atlas')


def runtime_root():
    source=APP/'tools/DuneAtlas';manifest=(source/'manifest.json').read_bytes()
    identity=hashlib.sha256(manifest+Path(__file__).read_bytes()).hexdigest()[:16]
    return DATA/'runtimes'/identity


def prepare(root):
    source=APP/'tools/DuneAtlas';root.mkdir(parents=True,exist_ok=True)
    definition=json.loads((source/'manifest.json').read_bytes())
    for relative,digest in definition['files'].items():
        path=Path(relative)
        if path.is_absolute() or '..' in path.parts:raise ValueError('Invalid Atlas package path.')
        original=source/path
        if hashlib.sha256(original.read_bytes()).hexdigest()!=digest:raise ValueError('Atlas package verification failed.')
        target=root/path;target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists():shutil.copyfile(original,target)
    for original,target in definition['bootstrapContexts'].items():
        if not (root/target).exists():shutil.copyfile(root/original,root/target)
    query='''param([Parameter(Mandatory)][string]$SqlFile,[Parameter(Mandatory)][string]$OutputFile,[int]$MaxRows=2000)
$ErrorActionPreference='Stop'
$script:AppDir='/opt/dst/app'
. /opt/dst/app/server/lib/DockerManager.ps1
. /opt/dst/app/server/lib/DockerDatabase.ps1
. /opt/dst/app/server/lib/Database.ps1
$context=Get-DuneDbContext
if(-not $context.ok){throw $context.message}
$result=Invoke-DuneSqlQuery -Ip docker -Sql ([IO.File]::ReadAllText($SqlFile)) -ReadOnly $true -MaxRows $MaxRows -TimeoutSec 25
$result | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $OutputFile -Encoding utf8
if(-not $result.ok){throw $result.error}
'''
    for folder in [root, root/'hagga', root/'polar']:
        folder.mkdir(exist_ok=True)
        (folder/'query.ps1').write_text(query)
        (folder/'remote.ps1').write_text('''param([Parameter(Mandatory)][string]$CommandFile,[Parameter(Mandatory)][string]$OutputFile,[int]$Timeout=25,[string]$InputFile)
$ErrorActionPreference='Stop'
$request=@{commandFile=$CommandFile;outputFile=$OutputFile;timeout=$Timeout;inputFile=$InputFile} | ConvertTo-Json -Compress
$request | & python3 /opt/dst/packaging/docker/map-observer-client.py
if($LASTEXITCODE -ne 0){throw 'Native Docker map observation failed.'}
''')


def serve(root):
    sys.path.insert(0,str(root))
    os.environ.update(DST_ATLAS_APP_ROOT=str(APP),DST_ATLAS_SNAPSHOT_ROOT=str(DATA/'snapshots'),
        DST_ATLAS_PREFERENCES_ROOT=str(DATA/'settings'),DST_ATLAS_ASSET_ROOT=str(DATA/'assets/icons'),
        DST_ATLAS_PROFILE_ROOT=str(DATA/'profiles'),DST_ATLAS_PORT='0')
    runpy.run_path(str(root/'server.py'),run_name='__main__')


def host():
    DATA.mkdir(parents=True,exist_ok=True)
    # Only the worker writes the private endpoint. The portal reads this
    # small record directly, including after restarts or image upgrades.
    ready=DATA/'docker-ready.json'
    root=runtime_root()
    with (DATA/'startup.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        ready.unlink(missing_ok=True)
        prepare(root)
        os.environ['DST_ATLAS_READY_FILE']=str(ready)
        try:
            serve(root)
        finally:
            ready.unlink(missing_ok=True)


if __name__=='__main__':
    host()
