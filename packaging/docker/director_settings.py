"""Persistent character-transfer policy in the owned Director startup INI."""
import hashlib
import json
import re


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
    eol = '\r\n' if '\r\n' in source else '\n'
    lines = source.splitlines(keepends=True)
    sections = [(index, header[1].lower()) for index, line in enumerate(lines)
                if (header := SECTION.fullmatch(line.rstrip('\r\n')))]
    modes = next(((index, sections[i + 1][0] if i + 1 < len(sections) else len(lines))
                  for i, (index, name) in enumerate(sections) if name == 'instancingmodes'), None)
    if modes is None:
        return source.rstrip('\r\n') + eol + '[ InstancingModes ]' + eol + 'Survival_1=Dimension' + eol
    start, end = modes
    if not lines[start].endswith('\n'):
        lines[start] += eol
    found = False
    for index in range(start + 1, end):
        line = lines[index]
        match = SETTING.fullmatch(line.rstrip('\r\n'))
        if not match or match[2].lower() != 'survival_1':
            continue
        found = True
        value = match[3]
        if value.strip() != 'Dimension':
            value_end = match.start(3) + len(value.rstrip())
            lines[index] = line[:match.start(3)] + 'Dimension' + line[value_end:]
    if not found:
        lines.insert(start + 1, 'Survival_1=Dimension' + eol)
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


def deploy_before_start(state, engine):
    saved = state.get('directorTransferOverrides', {})
    has_hagga = any(row['map'] == 'Survival_1' for row in state.get('worldPlan', {}).get('maps', []))
    if not saved and not has_hagga:
        return
    entry = state['services']['director']
    observed = engine.assert_owned(entry['id'], state['id'], 'director')
    if observed['State']['Status'] not in {'created', 'exited'}:
        return
    source = read_config(state, engine)
    updated = overlay(source, saved)
    if has_hagga:
        updated = hagga_transfer_instancing(updated)
    if updated != source:
        engine.upload_component_files(entry['id'], state['id'], 'director', {CONFIG_PATH: {'data': updated}})
        if read_config(state, engine) != updated:
            raise ValueError('Director settings could not be verified. Retry the battlegroup start.')
    state['directorIni'] = updated
