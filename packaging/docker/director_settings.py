"""Persistent character-transfer policy in the owned Director startup INI."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import tarfile

import yaml

from core_services import DATACENTER_ID


CONFIG_PATH = 'Tools/Battlegroups/Director/BattlegroupDirector/director_config.ini'
FIELDS = {
    'IncomingCharacterTransfers': ('Incoming character transfers', 'policy', '0'),
    'AcceptOutgoingCharacterTransfers': ('Allow outgoing transfers', 'boolean', 'true'),
    'ShouldDeleteOriginCharactersDuringTransfers': ('Delete the source character after transfer', 'boolean', 'true'),
    'FreeToTransferCharactersFrom': ('Free outgoing transfers', 'boolean', 'false'),
    'FreeToTransferCharactersTo': ('Free incoming transfers', 'boolean', 'false'),
    'ExportCharacterTimeout': ('Export timeout (seconds)', 'seconds', '900'),
    'ImportCharacterTimeout': ('Import timeout (seconds)', 'seconds', '900'),
    'ValidateBeforeImportCharacterTimeout': ('Validation timeout (seconds)', 'seconds', '180'),
    'ForceIsWorldClosed': ('Force world closed', 'boolean', 'false'),
    'ForceIsWorldClosingSoon': ('Force world closing soon', 'boolean', 'false'),
}
POLICIES = {'0': 'Default', '10': 'Deny all incoming', '20': 'Accept incoming from private',
            '30': 'Accept incoming from official', '40': 'Accept all incoming'}
KEYS = {key.lower(): key for key in FIELDS}
SECTION = re.compile(r'^\s*\[\s*([^\]]+?)\s*\]\s*(?:[;#].*)?$')
SETTING = re.compile(r'^(\s*)([A-Za-z0-9_]+)\s*=\s*([^;#\r\n]*)([;#].*)?$')


def battlegroup_settings(source):
    section = ''
    for index, line in enumerate(source.splitlines()):
        header = SECTION.fullmatch(line)
        if header:
            section = header[1].lower()
        elif section == 'battlegroup':
            match = SETTING.fullmatch(line)
            if match and (key := KEYS.get(match[2].lower())):
                yield index, key, match


def validate(key, value):
    if not isinstance(value, str):
        raise ValueError(f'Choose a supported value for {key}.')
    kind = FIELDS[key][1]
    value = value.lower().strip()
    if kind == 'boolean' and value in ('true', 'false'):
        return value
    if kind == 'policy':
        label = next((code for code, name in POLICIES.items() if value == name.lower().replace(' ', '')), None)
        if label is not None:
            return label
        if value in POLICIES:
            return value
    if kind == 'seconds' and re.fullmatch(r'[0-9]{1,10}', value) and 1 <= int(value) <= 2147483647:
        return str(int(value))
    raise ValueError(f'Choose a supported value for {key}.')


def configured(source):
    values = {key: field[2] for key, field in FIELDS.items()}
    for _, key, match in battlegroup_settings(source):
        values[key] = validate(key, match[3])
    return values


def overlay(source, saved):
    if not saved:
        return source
    eol = '\r\n' if '\r\n' in source else '\n'
    lines = source.splitlines()
    remaining = dict(saved)
    for index, key, match in battlegroup_settings(source):
        if key not in saved:
            continue
        suffix = ' ' + match[4] if match[4] else ''
        lines[index] = f'{match[1]}{key}={saved[key]}{suffix}'
        remaining.pop(key, None)
    if remaining:
        groups = [index for index, line in enumerate(lines)
                  if (header := SECTION.fullmatch(line)) and header[1].lower() == 'battlegroup']
        if not groups:
            lines.extend(['', '[ Battlegroup ]'])
            groups = [len(lines) - 1]
        insertion = groups[-1] + 1
        lines[insertion:insertion] = [f'{key}={value}' for key, value in remaining.items()]
    return eol.join(lines) + eol


def hagga_transfer_instancing(source):
    """Register Hagga in the Director's dimension map used by incoming transfers."""
    return instancing_mode(source, 'Survival_1', 'Dimension')


def instancing_mode(source, map_name, mode):
    eol = '\r\n' if '\r\n' in source else '\n'
    lines = source.splitlines(keepends=True)
    sections = [(index, header[1].lower()) for index, line in enumerate(lines)
                if (header := SECTION.fullmatch(line.rstrip('\r\n')))]
    modes = next(((index, sections[i + 1][0] if i + 1 < len(sections) else len(lines))
                  for i, (index, name) in enumerate(sections) if name == 'instancingmodes'), None)
    if modes is None:
        return source.rstrip('\r\n') + eol + '[ InstancingModes ]' + eol + f'{map_name}={mode}' + eol
    start, end = modes
    if not lines[start].endswith('\n'):
        lines[start] += eol
    found = False
    for index in range(start + 1, end):
        line = lines[index]
        match = SETTING.fullmatch(line.rstrip('\r\n'))
        if not match or match[2].lower() != map_name.lower():
            continue
        found = True
        value = match[3]
        if value.strip() != mode:
            value_end = match.start(3) + len(value.rstrip())
            lines[index] = line[:match.start(3)] + mode + line[value_end:]
    if not found:
        lines.insert(start + 1, f'{map_name}={mode}' + eol)
    return ''.join(lines)


def read_config(state, engine):
    entry = state.get('services', {}).get('director')
    if not entry or entry['phase'] != 'prepared':
        raise ValueError('Finish setting up the battlegroup first.')
    return engine.read_director_config(entry['id'], state['id']).decode('utf-8-sig')


def snapshot(source, saved):
    current = configured(source)
    values = {**current, **saved}
    revision = hashlib.sha256(json.dumps([source, saved], sort_keys=True).encode()).hexdigest()
    return {
        'fields': [{'key': key, 'label': label, 'kind': kind} for key, (label, kind, _) in FIELDS.items()],
        'policies': [{'value': code, 'label': label} for code, label in POLICIES.items()],
        'values': values,
        'revision': revision,
        'restartRequired': values != current,
    }


def read(state, engine):
    return snapshot(read_config(state, engine), state.get('directorTransferOverrides', {}))


def stage(state, engine, persist, request):
    source = read_config(state, engine)
    saved = state.get('directorTransferOverrides', {})
    current = snapshot(source, saved)
    if request.get('revision') != current['revision']:
        raise ValueError('Director settings changed. Reload them before saving.')
    changes = request.get('changes')
    if not isinstance(changes, dict) or changes.keys() - FIELDS.keys():
        raise ValueError('Only the supported Director transfer settings can be edited.')
    overrides = dict(saved)
    for key, value in changes.items():
        value = validate(key, value)
        if value != current['values'][key]:
            overrides[key] = value
    if overrides != saved:
        state['directorTransferOverrides'] = overrides
        persist(state)
    return snapshot(source, overrides)


MANAGED_KEYS = {'enableautomaticinstancescaling', 'minservers', 'numextraservers', 'maxparties',
                'authorizationpreset', 'battlegroupauthorizationpreset'}
STOCK_ARCHIVE = Path('/assets/server/images/battlegroup/server-bg-director.tar')
INI_NAME = 'Tools/Battlegroups/Director/BattlegroupDirector/director_config.ini'


@lru_cache(maxsize=1)
def stock_ini(archive, modified_ns):
    with tarfile.open(archive) as package:
        member = package.getmember('manifest.json')
        if member.size > 1024 * 1024:
            raise ValueError('The official Director image manifest is too large.')
        manifest = json.load(package.extractfile(member))
        layers = {tuple(row['Layers']) for row in manifest}
        if len(layers) != 1:
            raise ValueError('The official Director archive does not identify a single image.')
        for layer in reversed(next(iter(layers))):
            payload = package.extractfile(layer)
            if payload is None:
                continue
            with tarfile.open(fileobj=payload, mode='r|*') as content:
                for item in content:
                    if item.name.lstrip('./') == INI_NAME and item.isfile() and item.size <= 128 * 1024:
                        return content.extractfile(item).read().decode('utf-8-sig')
    raise ValueError('The official Director image has no bundled Director defaults.')


def read_stock_ini():
    try:
        return stock_ini(STOCK_ARCHIVE, STOCK_ARCHIVE.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError, tarfile.TarError) as error:
        raise ValueError('The official Director defaults could not be read. Check the installed server files.') from error


PRIVATE_KEY = re.compile(r'password|secret|token|credential|connectionstring|apikey|privatekey', re.I)


def editable_values(source, state):
    """Index existing Director knobs without exposing service configuration."""
    allowed_sections = {'battlegroup', 'logging', 'server', 'classicalinstancing', 'rmqsettings',
                        *(row['map'].casefold() for row in state.get('worldPlan', {}).get('maps', []))}
    values = {}
    duplicates = set()
    section = ''
    for index, line in enumerate(source.splitlines()):
        if header := SECTION.fullmatch(line):
            section = header[1].casefold()
        elif section in allowed_sections and (match := SETTING.fullmatch(line)):
            key = match[2].casefold()
            if key in MANAGED_KEYS or PRIVATE_KEY.search(key) or (section == 'battlegroup' and key in KEYS):
                continue
            identity = f'{section}/{key}'
            if identity in values:
                duplicates.add(identity)
            values[identity] = index, match, section
    return {key: field for key, field in values.items() if key not in duplicates}


def apply_yaml_values(source, state, defaults=''):
    saved = state.get('directorYamlOverrides', {})
    if not saved:
        return source
    current = editable_values(source, state)
    stock = editable_values(defaults, state)
    lines = source.splitlines(keepends=True)
    additions = {}
    for key, value in saved.items():
        if key in current:
            index, setting, _ = current[key]
            if value != setting[3].strip():
                end = setting.start(3) + len(setting[3].rstrip())
                lines[index] = lines[index][:setting.start(3)] + value + lines[index][end:]
        elif key in stock:
            _, setting, section = stock[key]
            additions.setdefault(section, []).append(f'{setting[2]}={value}')
    updated = ''.join(lines)
    eol = '\r\n' if '\r\n' in source else '\n'
    for section, settings in additions.items():
        index = next((i for i, line in enumerate(lines)
                      if (header := SECTION.fullmatch(line.rstrip('\r\n')))
                      and header[1].casefold() == section), None)
        extra = eol.join(settings) + eol
        if index is None:
            updated = updated.rstrip('\r\n') + eol + eol + f'[{section}]' + eol + extra
        else:
            prefix = ''.join(lines[:index + 1])
            if not prefix.endswith('\n'):
                prefix += eol
            lines[index + 1:index + 1] = [extra]
            updated = prefix + ''.join(lines[index + 1:])
        lines = updated.splitlines(keepends=True)
    return updated


DIRECTOR_INI_PATH = ('spec', 'utilities', 'director', 'spec', 'configFiles', 'files')
MAX_YAML_BYTES = 512 * 1024


class DirectorYamlDumper(yaml.SafeDumper):
    pass


class DirectorYamlLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError('Duplicate YAML keys.')
        return mapping


def represent_string(dumper, value):
    return dumper.represent_scalar('tag:yaml.org,2002:str', value, style='|' if '\n' in value else None)


DirectorYamlDumper.add_representer(str, represent_string)


def director_files(document):
    for key in DIRECTOR_INI_PATH:
        document = document[key]
    return document


def review_blueprint(value):
    if isinstance(value, list):
        return [review_blueprint(entry) for entry in value]
    if not isinstance(value, dict):
        return value
    return {key: ('dst-template-placeholder' if PRIVATE_KEY.search(str(key))
                  or (key == 'value' and PRIVATE_KEY.search(str(value.get('name', ''))))
                  else review_blueprint(entry))
            for key, entry in value.items()}


def director_blueprint(state, template, ini):
    document = review_blueprint(template)
    document.setdefault('metadata', {})['name'] = state['worldId']
    director_files(document)['director.ini'] = ini
    plan = state['worldPlan']
    profile = plan['profile']
    environment = {'HOST_DATACENTER_IP_ADDRESS': profile['address'], 'HOST_DATACENTER_ID': DATACENTER_ID}
    components = {'director': 'director', 'serverGateway': 'gateway', 'textRouter': 'text-router'}
    for name, utility in document['spec']['utilities'].items():
        spec = utility.get('spec', {})
        for variable in spec.get('envVars') or ():
            if variable.get('name') in environment:
                variable['value'] = environment[variable['name']]
        if component := plan.get('images', {}).get(components.get(name)):
            spec['image'] = component['image']
    native_maps = {row['map']: row for row in plan['maps']}
    for row in document['spec']['serverGroup']['template']['spec']['sets']:
        if native := native_maps.get(row['map']):
            row['partitions'] = native['partitions']
            limits = row['resources']['limits']
            mib = native['memoryBytes'] // (1024 ** 2)
            limits['memory'] = f'{mib}Mi'
    manual = state.get('manualPins', {})
    document['docker'] = {
        'advertisedPlayerAddress': profile['address'],
        'datacenterId': DATACENTER_ID,
        'region': profile['region'],
        'gamePortBase': profile['gamePortBase'],
        'keepWarm': {name: pins for name, row in native_maps.items()
                     if (pins := [part for part in row['partitions'] if manual.get(f'game-{part}')])},
    }
    return document


def director_yaml(source, state, defaults, template):
    effective = apply_yaml_values(source, state, defaults)
    fields = {**editable_values(defaults, state), **editable_values(effective, state)}
    groups = {}
    for _, setting, section in fields.values():
        groups.setdefault(section, []).append(f'{setting[2]}={setting[3].strip()}')
    ini = '\n'.join(line for group, values in groups.items() for line in (f'[{group}]', *values)) + '\n'
    blueprint = director_blueprint(state, template, ini)
    document = (
        '# Edit the director.ini block to change Director settings.\n'
        '# Use Settings > IP configurations to change the advertised address.\n'
        '# Use Edit Battlegroup for map and memory settings.\n'
        + yaml.dump(blueprint, Dumper=DirectorYamlDumper, sort_keys=False, allow_unicode=True)
    )
    revision = hashlib.sha256(json.dumps([source, state.get('directorYamlOverrides', {}), document],
                                        sort_keys=True).encode()).hexdigest()
    if len(document.encode('utf-8')) > MAX_YAML_BYTES - 100:
        raise ValueError('The installed BattleGroup YAML exceeds the editor limit.')
    return {'yaml': f'# DST Director revision {revision}\n{document}', 'revision': revision,
            'restartRequired': effective != source}


def stage_yaml(state, engine, persist, request, defaults, template):
    source = read_config(state, engine)
    current = director_yaml(source, state, defaults, template)
    if request.get('revision') != current['revision']:
        raise ValueError('Director settings changed. Reload the YAML before saving.')
    raw = request.get('yaml')
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > MAX_YAML_BYTES:
        raise ValueError('Enter a Director YAML file of up to 512 KiB.')
    if raw.splitlines()[:1] != [f'# DST Director revision {current["revision"]}']:
        raise ValueError('Reload or download the current Director YAML before editing.')
    try:
        document = yaml.load(raw, Loader=DirectorYamlLoader)
        original = yaml.safe_load(current['yaml'])
        files = director_files(document)
        ini = files['director.ini']
        if not isinstance(ini, str):
            raise ValueError()
        files['director.ini'] = director_files(original)['director.ini']
        if document != original:
            raise ValueError()
    except (KeyError, TypeError, ValueError, yaml.YAMLError, RecursionError):
        raise ValueError('Edit the director.ini block. Use IP configurations or Edit Battlegroup for the other settings.') from None

    expected = {**editable_values(defaults, state), **editable_values(source, state)}
    saved = dict(state.get('directorYamlOverrides', {}))
    edited = {}
    section = ''
    for line in ini.splitlines():
        if not line.strip():
            continue
        if header := SECTION.fullmatch(line):
            section = header[1].casefold()
            continue
        match = SETTING.fullmatch(line)
        identity = f'{section}/{match[2].casefold()}' if match else ''
        if identity not in expected or identity in edited:
            raise ValueError('Edit only the listed Director values. Use the separate transfer and map controls for managed settings.')
        value = match[3].strip()
        if match[4] or any(ord(char) < 32 for char in value):
            raise ValueError('Enter a single Director setting value without comments or control characters.')
        edited[identity] = value
    if edited.keys() != expected.keys():
        raise ValueError('Keep all listed Director settings in the YAML.')
    for identity, value in edited.items():
        installed_value = expected[identity][1][3].strip()
        if value != saved.get(identity, installed_value):
            if value == installed_value:
                saved.pop(identity, None)
            else:
                saved[identity] = value
    if saved != state.get('directorYamlOverrides', {}):
        state['directorYamlOverrides'] = saved
        persist(state)
    return director_yaml(source, state, defaults, template)


def current_missing(source, state):
    return state.get('directorYamlOverrides', {}).keys() - editable_values(source, state).keys()


def deploy_before_start(state, engine):
    saved = state.get('directorTransferOverrides', {})
    has_hagga = any(row['map'] == 'Survival_1' for row in state.get('worldPlan', {}).get('maps', []))
    if not saved and not has_hagga and not state.get('directorYamlOverrides'):
        return
    entry = state['services']['director']
    observed = engine.assert_owned(entry['id'], state['id'], 'director')
    if observed['State']['Status'] not in {'created', 'exited'}:
        return
    source = read_config(state, engine)
    defaults = read_stock_ini() if state.get('directorYamlOverrides') and current_missing(source, state) else ''
    updated = overlay(apply_yaml_values(source, state, defaults), saved)
    if has_hagga:
        updated = hagga_transfer_instancing(updated)
    if state.get('mapInstances'):
        from scale_protocol import native_director_ini
        from world_template import merge_instancing_modes, HAGGA, DESERT
        rows = [r for r in state['worldPlan']['maps'] if r['map'] in (HAGGA, DESERT)]
        if len(state['mapInstances'][DESERT]) > 1:
            updated = merge_instancing_modes(updated, {DESERT:'ClassicalInstancing'})
        updated = native_director_ini(updated, {'maps':rows}, state.get('manualPins'), state.get('mapModes'))
    if updated != source:
        engine.upload_component_files(entry['id'], state['id'], 'director', {CONFIG_PATH: {'data': updated}})
        if read_config(state, engine) != updated:
            raise ValueError('Director settings could not be verified. Retry the battlegroup start.')
    state['directorIni'] = updated
