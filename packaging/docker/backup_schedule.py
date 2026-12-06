"""Native backup scheduling policy. No browser, cron, SSH or game lifecycle."""
from datetime import datetime,timedelta,timezone
import re
import uuid

from backup_mirror_control import protected_ids

PRESETS={'Off':'Disabled','Hourly':'Every hour (on the hour)','Every6Hours':'Every6 hours',
         'DailyUtc04':'Daily at04:00','TwiceDailyUtc':'Twice daily (04:00 and16:00)',
         'WeeklyMonUtc04':'Weekly, Monday04:00'}


def settings(state):
    value=state.get('backupSchedule') or {'preset':'Off','keepLast':0,'keepLastPods':10,'keepDaysPods':0}
    if not isinstance(value,dict) or not isinstance(value.get('preset'),str) or value['preset'] not in PRESETS:raise ValueError('The saved backup preset needs review.')
    for key,maximum in [('keepLast',1000),('keepLastPods',100),('keepDaysPods',365)]:
        if type(value.get(key)) is not int or not 0<=value[key]<=maximum:raise ValueError('The saved backup retention needs review.')
    return value


def configure(state,request,now):
    value={key:request.get(key,default) for key,default in [('preset','Off'),('keepLast',0),('keepLastPods',10),('keepDaysPods',0)]}
    settings({'backupSchedule':value})
    value.update(configuredAt=now,revision=uuid.uuid4().hex)
    state['backupSchedule']=value
    return value


def slot(preset,now):
    if preset=='Off':return None
    if preset not in PRESETS:raise ValueError('Choose a supported backup preset.')
    current=datetime.fromtimestamp(now,timezone.utc).replace(minute=0,second=0,microsecond=0)
    if preset=='Every6Hours':current=current.replace(hour=(current.hour//6)*6)
    elif preset in {'DailyUtc04','TwiceDailyUtc','WeeklyMonUtc04'}:
        hours=[4,16] if preset=='TwiceDailyUtc' else [4]
        eligible=[current.replace(hour=hour) for hour in hours if current>=current.replace(hour=hour)]
        current=max(eligible) if eligible else (current-timedelta(days=1)).replace(hour=max(hours))
        if preset=='WeeklyMonUtc04':current-=timedelta(days=current.weekday())
    return current.timestamp()


def due(state,now):
    config=settings(state);at=slot(config['preset'],now)
    if at is None or at<float(config.get('configuredAt',now)) or now-at>1800:return None
    # Changing retention or disabling/re-enabling within the same slot does
    # not authorize another backup of that slot.
    run=state.get('scheduledBackup',{})
    if isinstance(run.get('slot'),(int,float)) and at<=run['slot']:return None
    return at


def deletion_blocks(state):
    blocked = {identifier: 'Backup needs to finish mirroring.' for identifier in protected_ids(state)}
    restore = state.get('restore', {})
    if restore.get('backupId') and restore.get('phase') != 'completed':
        blocked[restore['backupId']] = 'Backup is protected by restore recovery.'
    migration = state.get('bundleMigration', {})
    if migration.get('backupId') and migration.get('phase') != 'completed':
        blocked[migration['backupId']] = 'Backup is protected by migration recovery.'
    for key, field in (('updateRun', 'backupId'), ('worldRestart', 'backupId'),
                       ('worldRestart', 'freshBackupId'), ('worldResearchRecovery', 'backupId'),
                       ('pendingBundleSettings', 'backupId')):
        identifier = state.get(key, {}).get(field)
        if identifier:
            blocked[identifier] = 'Backup is protected for recovery.'
    for identifier, entry in state.get('backups', {}).items():
        if entry.get('phase') != 'completed':
            blocked[identifier] = 'Backup is not ready for deletion.'
        elif entry.get('verification', {}).get('phase') in {'preparing', 'running'}:
            blocked[identifier] = 'Backup is being verified.'
        elif entry.get('export', {}).get('phase') in {'preparing', 'running'}:
            blocked[identifier] = 'Backup is being prepared for download.'
        elif not re.fullmatch(r'[a-f0-9]{64}', entry.get('sha256') or ''):
            blocked[identifier] = 'Backup is missing its recorded checksum.'
    return blocked


def retained_ids(state,keep):
    if not keep:
        return []
    rows=sorted(((key,value) for key,value in state.get('backups',{}).items() if value.get('phase')=='completed'),
                key=lambda row:row[1]['createdAt'],reverse=True)
    blocked=deletion_blocks(state)
    return [key for key,_ in rows[max(1,keep):] if key not in blocked]


def snapshot(state,now,worker_alive):
    config=settings(state)
    return {**{key:config[key] for key in ('preset','keepLast','keepLastPods','keepDaysPods')},
            'enabled':config['preset']!='Off','vmTimezone':'UTC',
            'vmNowUtc':datetime.fromtimestamp(now,timezone.utc).isoformat(),
            'crondRunning':worker_alive,'crondStatusRaw':state.get('backupSchedulerError') or 'Docker backup worker; runs independently of the browser.',
            'hasUnmanagedBackupLines':False,'managedBlockLooksTampered':False,'inferredFromUnmanaged':False,
            'presets':[{'id':key,'label':value} for key,value in PRESETS.items()],
            'backend':'docker','schedulerError':state.get('backupSchedulerError'),
            'lastRun':{key:state['scheduledBackup'][key] for key in ('phase','error','startedAt','finishedAt') if key in state['scheduledBackup']} if state.get('scheduledBackup') else None,
            'cleanup':{key:state['backupCleanup'][key] for key in ('phase','error') if key in state['backupCleanup']} if state.get('backupCleanup') else None}


def history(state,recent=10):
    if type(recent) is not int or not 1<=recent<=5000:raise ValueError('Choose between one and5000 recent backups.')
    rows=sorted(((key,value) for key,value in state.get('backups',{}).items() if value.get('phase')=='completed'),key=lambda row:row[1]['createdAt'],reverse=True)
    blocked=deletion_blocks(state)
    return {'recent':[{'path':'/backups/'+value['name'],'originalFilename':value.get('originalFilename',''),'sizeBytes':value['bytes'],'mtimeEpoch':value['createdAt'],
                       'mtimeIso':datetime.fromtimestamp(value['createdAt'],timezone.utc).isoformat(),
                       'verificationPhase':value.get('verification',{}).get('phase','unverified'),
                       'verificationError':value.get('verification',{}).get('error',''),
                       'deleteBlockedReason':blocked.get(key)} for key,value in rows[:recent]],
            'total':len(rows),'dumpDirPath':'/backups','dumpDirSize':str(sum(value['bytes'] for _,value in rows))+' bytes',
            'logPath':'Docker backup operation history',
            'logTail':'\n'.join(value.get('error') or (value['name']+': '+value['phase'])
                               for value in sorted(state.get('backups',{}).values(),key=lambda value:value['createdAt'],reverse=True)[:50])}
