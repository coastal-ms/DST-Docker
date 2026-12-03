"""Read the stock Funcom world definition; preserve its map catalogue."""
import copy
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import re

REGIONS = ['Asia','Europe','North America','Oceania','South America']


def validate_profile(value):
    name=value.get('name','')
    if not isinstance(name,str) or not 1<=len(name)<=50 or any(ord(c)<32 for c in name):
        raise ValueError('World name must contain 1–50 printable characters.')
    region=value.get('region','')
    if region not in REGIONS: raise ValueError('Choose a supported world region.')
    address=value.get('address','')
    if not isinstance(address,str) or not address or len(address)>253: raise ValueError('Enter the server address.')
    try: ipaddress.ip_address(address)
    except ValueError:
        labels=address.removesuffix('.').split('.')
        if not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',label) for label in labels):
            raise ValueError('Enter a valid IP address or hostname.')
    base=value.get('gamePortBase',7777)
    if type(base) is not int or not 1024<=base<=65535: raise ValueError('Choose a valid game-port base.')
    return {'name':name,'region':region,'address':address,'gamePortBase':base}


# Funcom adds these maps through setup/update_maps.sh, outside the base YAML.
# Keep the verified allocation order used by its retail update.
RETAIL_MAPS = ('CB_Halloween_Event_Shipwreck_01', 'CB_Dungeon_TheFacility', 'PolarCap_1')


def preserve_retail_partition_ids(template, installed):
    """Keep existing IDs for maps that Funcom first added through update_maps.sh."""
    existing_by_id = {row['id']: (row['map'], row['dimension']) for row in installed}
    retail_ids = {}
    for identifier, identity in existing_by_id.items():
        if identity[0] in RETAIL_MAPS:
            if identity in retail_ids:
                raise ValueError('Existing retail map partitions are ambiguous; review required.')
            retail_ids[identity] = identifier

    resolved = {}
    assigned = set()
    for row in template['partitions']:
        identity = (row['map'], row['dimension'])
        identifier = retail_ids.get(identity, row['id'])
        if identifier in assigned or existing_by_id.get(identifier, identity) != identity:
            raise ValueError(f'Partition {identifier} conflicts with the installed map catalogue; review required.')
        resolved[row['id']] = identifier
        assigned.add(identifier)

    if all(upstream == existing for upstream, existing in resolved.items()):
        return template

    result = copy.deepcopy(template)
    for row in result['partitions']:
        row['id'] = resolved[row['id']]
    result['partitions'].sort(key=lambda row: row['id'])
    spec = result['world']['spec']
    for group in spec['database']['template']['spec']['deployment']['spec']['worldPartitions']:
        for partition in group['partitions']:
            partition['id'] = resolved[partition['id']]
    for item in spec['serverGroup']['template']['spec']['sets']:
        if 'partitions' in item:
            item['partitions'] = [resolved[identifier] for identifier in item['partitions']]
    return result


def installed_template(template, state):
    """Reapply the saved partition layout when opening the same official package."""
    plan = state.get('partitionPlan', {})
    if plan.get('sha256') != template.get('sha256') or not plan.get('rows'):
        return template
    return preserve_retail_partition_ids(template, plan['rows'])


def add_map_updates(world, script):
    declaration = re.search(r'^map_dict=\(\s*\n(.*?)^\)', script, re.MULTILINE | re.DOTALL)
    if not declaration:
        return {}
    limits = dict(re.findall(r'^\s*\["([A-Za-z0-9_]+)"\]="([1-9][0-9]*Gi)"\s*$', declaration[1], re.MULTILINE))
    spec = world['spec']
    sets = spec['serverGroup']['template']['spec']['sets']
    groups = spec['database']['template']['spec']['deployment']['spec']['worldPartitions']
    known_sets = {row['map'] for row in sets}
    known_groups = {row['map'] for row in groups}
    next_id = max(part['id'] for group in groups for part in group['partitions']) + 1
    modes = {}
    for name in RETAIL_MAPS:
        if name not in limits:
            continue
        if (name in known_sets) != (name in known_groups):
            raise ValueError('Official map update has inconsistent partition and server definitions.')
        if name in known_sets:
            continue
        sets.append({'map': name, 'replicas': 0, 'resources': {'limits': {'memory': limits[name]}}})
        groups.append({'map': name, 'partitions': [{'id': next_id, 'dimension': 0, 'disable': False,
                                                   'minX': 0, 'minY': 0, 'maxX': 1, 'maxY': 1}]})
        next_id += 1
        if re.search(r'^' + re.escape(name) + r'\s*=\s*ClassicalInstancing\s*$', script, re.MULTILINE):
            modes[name] = 'ClassicalInstancing'
    files = spec['utilities']['director']['spec']['configFiles']['files']
    files['director.ini'] = merge_instancing_modes(files['director.ini'], modes)
    return modes


def merge_instancing_modes(source, modes):
    if not modes:
        return source
    section = re.search(r'^\s*\[\s*InstancingModes\s*\][^\S\n]*\n(.*?)(?=^\s*\[|\Z)', source, re.MULTILINE | re.DOTALL)
    content = section[1] if section else ''
    additions = ''.join(name + '=' + mode + '\n' for name, mode in modes.items()
                        if not re.search(r'^\s*' + re.escape(name) + r'\s*=', content, re.MULTILINE | re.IGNORECASE))
    if not additions:
        return source
    if section:
        return source[:section.start(1)] + additions + source[section.start(1):]
    return source.rstrip() + '\n\n[ InstancingModes ]\n' + additions


def read_template(path=Path('/assets/server/scripts/setup/templates/world-template.yaml')):
    import yaml
    raw=path.read_text(encoding='utf-8')
    replaced=re.sub(r'\{[A-Z_]+\}',lambda match:'dst-template-placeholder',raw)
    world=yaml.safe_load(replaced)
    if world.get('kind')!='BattleGroup': raise ValueError('Official world template kind is unsupported.')
    update_path = path.parent.parent / 'update_maps.sh'
    update = update_path.read_text(encoding='utf-8') if update_path.is_file() else ''
    modes = add_map_updates(world, update) if update else {}
    deployment=world['spec']['database']['template']['spec']['deployment']['spec']
    rows=[]
    seen=set()
    for group in deployment['worldPartitions']:
        map_name=group['map']
        if not re.fullmatch(r'[A-Za-z0-9_]+',map_name): raise ValueError('Invalid map identifier in official template.')
        for partition in group['partitions']:
            identifier=partition['id']
            if type(identifier) is not int or identifier<=0 or identifier in seen: raise ValueError('Invalid or duplicate official partition.')
            seen.add(identifier)
            box={key:partition[source] for key,source in [('min_x','minX'),('min_y','minY'),('max_x','maxX'),('max_y','maxY')]}
            if any(type(value) not in {int,float} or not math.isfinite(value) for value in box.values()): raise ValueError('Invalid partition bounds.')
            if box['min_x']>box['max_x'] or box['min_y']>box['max_y']: raise ValueError('Invalid partition bounds order.')
            dimension=partition.get('dimension',0)
            blocked=partition.get('disable',False)
            if type(dimension) is not int or dimension<0 or type(blocked) is not bool: raise ValueError('Invalid partition properties.')
            rows.append({'id':identifier,'map':map_name,'dimension':dimension,
                         'blocked':blocked,'definition':{'type':'box2d_array','box':box}})
    if not rows: raise ValueError('Official template contains no world partitions.')
    return {'sha256':hashlib.sha256((raw + ('\0' + update if update else '')).encode('utf-8')).hexdigest(),'partitions':sorted(rows,key=lambda row:row['id']), 'world':world, 'mapInstancingModes':modes}


def fresh_partition_sql(rows):
    statements=['BEGIN; SET LOCAL search_path TO dune,public;',
                "DO $$BEGIN IF EXISTS (SELECT 1 FROM dune.world_partition) THEN RAISE EXCEPTION 'World partitions already exist; refusing to overwrite them'; END IF; END$$;"]
    for row in rows:
        definition=json.dumps(row['definition'],separators=(',',':'))
        map_name=row['map'].replace("'","''")
        statements.append("INSERT INTO dune.world_partition(partition_id,map,partition_definition,dimension_index,blocked) VALUES ("+
                          str(row['id'])+",'"+map_name+"','"+definition+"'::jsonb,"+str(int(row['dimension']))+","+('true' if row['blocked'] else 'false')+");")
    statements.append("SELECT setval('dune.world_partition_partition_id_seq',(SELECT max(partition_id) FROM dune.world_partition)); COMMIT;")
    return '\n'.join(statements)
