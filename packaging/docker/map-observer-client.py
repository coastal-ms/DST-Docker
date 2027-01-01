"""Transport bundled Atlas observations to the matching isolated PID reader."""
import base64
import json
import os
from pathlib import Path
import re
import socket
import sys


def selected_partition(folder):
    value = os.environ.get('DST_ATLAS_PARTITION')
    if not value:
        try:
            value = str(json.loads((Path(folder)/'runtime-context.json').read_text()).get('partition', ''))
        except (OSError, ValueError):
            value = ''
    if value and not re.fullmatch(r'[1-9][0-9]{0,5}', value):
        raise ValueError('Invalid Atlas map partition.')
    return value or None


if __name__=='__main__':
    if len(sys.argv)==1:
        request=json.load(sys.stdin)
    else:
        options=dict(zip(sys.argv[1::2],sys.argv[2::2]))
        request={'commandFile':options['-CommandFile'],'outputFile':options['-OutputFile'],
                 'inputFile':options.get('-InputFile'),'timeout':options.get('-Timeout',25)}
    folder=Path(request['commandFile']).resolve().parent
    allowed=Path('/data/state/DuneServer/atlas/runtimes').resolve()
    if not folder.is_relative_to(allowed):raise ValueError('Observer source is outside the packaged runtime.')
    partition='polar' if folder.name == 'polar' else selected_partition(folder) or ('1' if folder.name == 'hagga' else '8')
    body={'command':Path(request['commandFile']).read_text().replace('\r',''),
          'timeout':min(300,max(1,int(request['timeout']))),
          'input':base64.b64encode(Path(request['inputFile']).read_bytes()).decode() if request.get('inputFile') else ''}
    targets=[Path('/map-control/game-'+partition+'.sock')]
    setup=Path(request['commandFile']).name.startswith('reader-setup-')
    if setup:
        # Each isolated PID reader needs its own copy of the O_RDONLY tools.
        targets = [path for path in Path('/map-control').glob('game-*.sock')
                   if re.fullmatch(r'game-(?:[1-9][0-9]{0,5}|polar)\.sock', path.name)]
        if not targets:raise RuntimeError('No native map reader is running.')
    completed=0
    for target in targets:
        connection=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);connection.settimeout(body['timeout']+5)
        try:
            try:connection.connect(str(target))
            except (FileNotFoundError,ConnectionRefusedError):
                if setup:continue
                raise
            connection.sendall(json.dumps(body).encode()+b'\n')
            with connection.makefile('rb') as stream:raw=stream.readline(48*1024*1024)
            reply=json.loads(raw)
            if not reply['ok']:
                sys.stderr.buffer.write(base64.b64decode(reply.get('error','')))
                sys.exit(reply.get('exitCode',1) or 1)
            Path(request['outputFile']).write_bytes(base64.b64decode(reply['output']))
            completed+=1
        finally:connection.close()
    if not completed:raise RuntimeError('No native map reader is available.')

# The collector already owns the profile and the isolated map sockets.
# Only its database worker touches the connection. Never accept viewer SQL.
_connection = None
_config = None
REGIONS = {'DeepDesert': '8', 'HaggaBasin': '1', 'PolarCap_1': 'polar'}


def partition_names():
    try:
        names = json.loads(Path('/data/config/DuneServer/docker-atlas-partition-names.json').read_text())
    except (OSError, ValueError):
        return {}
    return names if isinstance(names, dict) else {}


def snapshot(sql):
    import psycopg
    import database
    global _connection, _config
    try:
        maintenance = database.CONFIG.parent / 'docker-maintenance.json'
        if maintenance.exists() and json.loads(maintenance.read_text()).get('active'):
            raise RuntimeError('Maintenance in progress')
        config, password = database.load_config(database.CONFIG)
        if _connection is None or _connection.closed or _config != (config, password):
            if _connection is not None:
                _connection.close()
            _connection = psycopg.connect(host=config['host'], port=config.get('port', 5432),
                dbname=config['database'], user=config['user'], password=password,
                connect_timeout=8, application_name='DST Docker Atlas',
                options='-c statement_timeout=25000 -c lock_timeout=5000')
            _connection.read_only = True
            _config = (config, password)
        with _connection.transaction():
            row = _connection.execute(sql).fetchone()
            return json.loads(row[0])
    except Exception:
        if _connection is not None:
            _connection.close()
        _connection = _config = None
        raise RuntimeError('Read-only Atlas snapshot unavailable') from None


def observe(region, command, source=b'', timeout=5, partition=None):
    import subprocess
    if partition is not None and not re.fullmatch(r'[1-9][0-9]{0,5}', str(partition)):
        raise ValueError('Invalid Atlas map partition.')
    name = str(partition) if partition is not None and region != 'PolarCap_1' else REGIONS[region]
    target = Path('/map-control/game-' + name + '.sock')
    body = {'command': command, 'timeout': timeout, 'input': base64.b64encode(source).decode()}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(timeout + 2)
        connection.connect(str(target))
        connection.sendall(json.dumps(body).encode() + b'\n')
        with connection.makefile('rb') as stream:
            reply = json.loads(stream.readline(48*1024*1024))
    if not reply.get('ok'):
        raise OSError('Map observer unavailable')
    return subprocess.CompletedProcess([], 0, base64.b64decode(reply['output'], validate=True))


def batch(root, command, source, timeout):
    region = {'hagga':'HaggaBasin','polar':'PolarCap_1'}.get(Path(root).name,'DeepDesert')
    partition = selected_partition(root)
    if partition is None:
        return observe(region, command, source, timeout)
    return observe(region, command, source, timeout, partition)


def running_maps():
    found = {}
    for region, token in [('DeepDesert','DeepDesert_1'),('HaggaBasin','Survival_1'),('PolarCap_1','PolarCap_1')]:
        command = """for d in /proc/[0-9]*; do
            readlink "$d/exe" 2>/dev/null | grep -q DuneSandboxServer || continue
            grep -aqF '%s' "$d/cmdline" || continue
            echo "${d##*/} $(cut -d ' ' -f22 "$d/stat")"; break
        done""" % token
        try:
            pid, started = observe(region, command).stdout.decode().split()
            if started.isdecimal():
                found[region] = (int(pid), started)
        except (OSError, ValueError, KeyError):
            continue
    return found


def build_for(region, context):
    pid, started = context.get('pid'), str(context.get('startTime'))
    if type(pid) is not int or pid <= 0 or not started.isdecimal():
        return None
    partition = context.get('partition')
    if partition is None:
        if running_maps().get(region) != (pid, started):
            return None
        digest = observe(region, f'sha256sum /proc/{pid}/exe', timeout=60).stdout.split()
        return digest[0].decode() if digest and running_maps().get(region) == (pid, started) else None
    try:
        check = f'test "$(cut -d " " -f22 /proc/{pid}/stat)" = "{started}"'
        digest = observe(region, f'{check} && sha256sum /proc/{pid}/exe && {check}',
                         timeout=60, partition=partition).stdout.split()
        return digest[0].decode() if digest else None
    except OSError:
        return None
