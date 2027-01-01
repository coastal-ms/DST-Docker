"""Bounded, versioned user selections; contains no game or connection state."""
import json,re,os,threading,hashlib
from pathlib import Path

_lock=threading.Lock()
_regions=('DeepDesert','HaggaBasin','PolarCap_1')
_speeds=(1,3,5,10,30,60)

def load_timing(root):
 path=Path(root)/'timing-v1.json'
 try:
  if path.stat().st_size>128:return None
  seconds=json.loads(path.read_text(encoding='utf-8'))
  if type(seconds) is int and seconds in _speeds:return seconds
 except (OSError,ValueError):pass
 return None

def save_timing(root,seconds):
 if type(seconds) is not int or seconds not in _speeds:raise ValueError('Invalid refresh speed')
 with _lock:
  path=Path(root)/'timing-v1.json'
  temp=path.with_name('timing-v1.'+str(os.getpid())+'.tmp')
  temp.write_text(json.dumps(seconds),encoding='utf-8')
  temp.replace(path)

def validate_layers(layers):
 if not isinstance(layers,list) or len(layers)>256:raise ValueError('Invalid selections')
 known={'players','vehicles','bases','resources','spice-small','spice-medium','spice-large','flour','worms','storms','history','grid'}
 for layer in layers:
  if not isinstance(layer,str) or len(layer)>160 or (layer not in known and not re.fullmatch(r'poi:[A-Za-z0-9:._-]+',layer)):
   raise ValueError('Invalid layer')
 # Upgrade the old combined checkbox to the new Large-only default.
 if 'resources' in layers:
  layers=[v for v in layers if v!='resources']+([] if any(v.startswith('spice-') for v in layers) else ['spice-large'])
 return sorted(set(layers))

def validate(value):
 if not isinstance(value,dict) or set(value)-{'region','layers','refreshSeconds','layersByRegion','keepLive','partition'}:raise ValueError('Invalid selections')
 region=value.get('region')
 if region not in _regions:raise ValueError('Invalid map')
 seconds=value.get('refreshSeconds',3)
 if type(seconds) is not int or seconds not in _speeds:raise ValueError('Invalid refresh speed')
 result={'region':region,'layers':validate_layers(value.get('layers')),'refreshSeconds':seconds}
 if 'partition' in value:
  partition=value['partition']
  if type(partition) is not int or not 1<=partition<=999999:raise ValueError('Invalid map partition')
  result['partition']=partition
 if 'keepLive' in value:
  if type(value['keepLive']) is not bool:raise ValueError('Invalid Keep Live setting')
  result['keepLive']=value['keepLive']
 if 'layersByRegion' in value:
  profiles=value['layersByRegion']
  if not isinstance(profiles,dict) or set(profiles)-set(_regions):raise ValueError('Invalid map selections')
  result['layersByRegion']={name:validate_layers(layers) for name,layers in profiles.items()}
  result['layersByRegion'][region]=result['layers']
 return result

def load(root):
 try:
  path=Path(root)/'preferences-v1.json'
  if path.stat().st_size>4*40960:return None
  return validate(json.loads(path.read_text(encoding='utf-8')))
 except (OSError,ValueError):return None

def write(root,value):
 path=Path(root)/'preferences-v1.json'
 temp=path.with_name('preferences-v1.'+str(os.getpid())+'.tmp')
 temp.write_text(json.dumps(value,ensure_ascii=True),encoding='utf-8');temp.replace(path)
 return value

def save(root,value):
 with _lock:return write(root,validate(value))

def user_root(root,user):
 if not isinstance(user,str) or not re.fullmatch(r'[a-z0-9-]{8,100}',user):raise ValueError('Invalid preference identity')
 return Path(root)/'viewer-preferences'/hashlib.sha256(user.encode()).hexdigest()

def load_user(root,user):
 value=load(user_root(root,user))
 # Only local DST can inherit the former shared preferences.
 return value if value is not None else load(root) if user=='local-host' else None

def save_user(root,user,value):
 folder=user_root(root,user);folder.mkdir(parents=True,exist_ok=True)
 value=validate(value)
 with _lock:
  previous=load_user(root,user)
  profiles=dict(previous.get('layersByRegion',{previous['region']:previous['layers']})) if previous else {}
  profiles[value['region']]=value['layers']
  return write(folder,{**value,'layersByRegion':profiles})
