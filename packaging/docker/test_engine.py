import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
import json
import struct
import time

spec = importlib.util.spec_from_file_location('engine', Path(__file__).with_name('engine.py'))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


class AtlasBudgetTests(unittest.TestCase):
    def test_combined_budget(self):
        for count in (1, 2, 4, 8, 16, 32, 64, 128):
            with patch.object(engine.os, 'cpu_count', return_value=count):
                collector = 15_000_000 if count == 1 else count * 25_000_000
                self.assertGreaterEqual(engine.atlas_reader_quota(), 10_000_000)
                for readers in (1,2,3):
                    self.assertLess(collector + readers * engine.atlas_reader_quota(readers), count * 50_000_000)

    def test_adjust_only_owned_reader_without_restarting_game(self):
        client=engine.Engine()
        observed={'Id':'reader','HostConfig':{'NanoCpus':104_000_000}}
        def update(method,path,body):
            self.assertEqual((method,path),('POST','/containers/reader/update'))
            observed['HostConfig'].update(body)
        with patch.object(engine.os,'cpu_count',return_value=16), \
                patch.object(client,'assert_owned',return_value=observed) as check, \
                patch.object(client,'request',side_effect=update) as request:
            for count in (1,2,3,3):
                client.resize_map_observer('reader','world',8,count)
                check.assert_called_with('reader','world','map-observer-8')
                self.assertEqual(observed['HostConfig']['NanoCpus'],312_000_000//count)
            self.assertEqual(request.call_count,3)


class RabbitMQCliProfileTests(unittest.TestCase):
    def test_stopped_stock_broker_gets_default_only_when_env_file_is_absent(self):
        for status in (200, 404):
            with self.subTest(archive_status=status):
                client = engine.Engine()
                observed = {'State': {'Status': 'exited'},
                            'Config': {'Healthcheck': {'Test': list(engine.RABBITMQ_PING)}}}
                with patch.object(client, 'assert_owned', return_value=observed), \
                        patch.object(engine, 'EngineConnection') as connection, \
                        patch.object(client, 'upload_component_files') as upload:
                    connection.return_value.getresponse.return_value.status = status
                    self.assertEqual(client.install_default_rabbitmq_cli_profile('broker', 'world', 'rmq-game'),
                                     status == 404)
                    path = engine.RABBITMQ_CLI_ENV_PATH
                    connection.return_value.request.assert_called_once_with(
                        'HEAD', '/containers/broker/archive?path=/' + path)
                    if status == 404:
                        upload.assert_called_once_with('broker', 'world', 'rmq-game',
                                                       {path: {'data': engine.RABBITMQ_CLI_ENV}})
                    else:
                        upload.assert_not_called()

    def test_running_and_custom_health_checks_are_left_alone(self):
        client = engine.Engine()
        for state, test in (('running', list(engine.RABBITMQ_PING)), ('exited', ['NONE'])):
            with self.subTest(state=state, test=test):
                observed = {'State': {'Status': state}, 'Config': {'Healthcheck': {'Test': test}}}
                with patch.object(client, 'assert_owned', return_value=observed), \
                        patch.object(engine, 'EngineConnection') as connection:
                    self.assertFalse(client.install_default_rabbitmq_cli_profile('broker', 'world', 'rmq-admin'))
                    connection.assert_not_called()


class RecordingEngine(engine.Engine):
    def __init__(self, labels=None): self.calls=[]; self.labels=labels or {}
    def request(self, method, path, body=None, expected=None, timeout=30):
        self.calls.append((method, path, body))
        if path.endswith('/json'): return {'Config': {'Labels': self.labels}}
        if '/containers/create?' in path: return {'Id': 'a' * 64}
        return {}


class EngineTests(unittest.TestCase):
    def test_director_retries_shorter_tail_without_accepting_stale_or_false_ready(self):
        now=time.time()
        def frame(at,ready):
            data=('Received server state: '+json.dumps(dict(partitionId=2,reportTimestamp=at,ready=ready,players=[]))).encode()
            return bytes([1,0,0,0])+struct.pack('>I',len(data))+data
        client=RecordingEngine({'io.dst.managed':'true','io.dst.project':'a'*32,'io.dst.component':'director'})
        for responses, expected in [
            ([b'',frame(now,True)], True),
            ([OSError(),frame(now,False)], False),
            ([b'bad',frame(now-90,True),b'',b''], None),
            ([b'',b'',b'',frame(now,True)], True),
        ]:
            with self.subTest(expected=expected), patch.object(engine,'EngineConnection') as factory:
                conn=factory.return_value
                response=conn.getresponse.return_value
                response.status=200
                response.read.side_effect=responses
                result=client.game_heartbeats('own','a'*32)
                self.assertIs(result.get(2,{}).get('ready'),expected)
                self.assertEqual([call.args[1].split('tail=')[1] for call in conn.request.call_args_list],
                                 ['3000','500','100','20'][:len(responses)])
                self.assertEqual(conn.close.call_count,len(responses))

    def test_backup_export_recovers_a_removed_manager_image_with_a_qualified_helper(self):
        project = 'a' * 32
        request = {'id': 'b' * 32, 'name': 'backup-123-12345678.dump',
                   'sha256': 'c' * 64, 'bytes': 123}
        class Client(engine.Engine):
            original = None
            fallback = {'Id': 'sha256:new', 'Config': {'Labels': {'io.dst.backup-export-helper': '2'}}}
            created = None
            def inspect(self, identifier):
                return {'Image': 'sha256:old', 'Mounts': [
                    {'Type': 'volume', 'Destination': '/control', 'Name': 'owned-control'}]}
            def request(self, method, path, body=None, expected=None, timeout=30):
                if path == '/volumes/dst-' + project + '-backups':
                    return {'Labels': {'io.dst.managed': 'true', 'io.dst.project': project}}
                if path == '/volumes/owned-control':
                    return {'Labels': {'com.docker.compose.volume': 'dst-control'}}
                if path == '/images/sha256%3Aold/json': return self.original
                if path == '/images/dst-docker-manager%3Alocal/json': return self.fallback
                if method == 'POST':
                    self.created = body
                    return {'Id': 'd' * 64}
                return None
        client = Client()
        with patch.dict('os.environ', {'HOSTNAME': 'manager'}):
            client.create_backup_export_job(project, request)
            self.assertEqual(client.created['Image'], 'sha256:new')
            client.original = {'Id': 'sha256:old'}
            client.create_backup_export_job(project, {**request, 'name': 'backup-123-12345678.backup'})
            self.assertEqual(client.created['Image'], 'sha256:old')
            client.original = None
            for fallback in (None, {'Id': 'untrusted', 'Config': {'Labels': {}}},
                             {'Id': 'wrong-protocol', 'Config': {'Labels': {'io.dst.backup-export-helper': '1'}}}):
                client.fallback = fallback
                client.created = None
                with self.assertRaisesRegex(ValueError, 'backup storage helper is unavailable'):
                    client.create_backup_export_job(project, request)
                self.assertIsNone(client.created)

    def test_game_stop_completes_after_its_full_grace_period_without_removing_storage(self):
        project='a'*32
        class Client(RecordingEngine):
            def __init__(self):super().__init__();self.stopped=False
            def assert_owned(self,identifier,owner,component=None):
                self.assertions=(identifier,owner,component)
                return {'State':{'Status':'exited' if self.stopped else 'running'}}
            def exec_internal(self,*args):return '7 1000 DuneSandboxServ\n' if args[-1][0]=='ps' else ''
            def request(self,method,path,body=None,expected=None,timeout=30):
                self.calls.append((method,path,body));self.stopped=True
        client=Client()
        with patch('engine.time.monotonic',side_effect=[0,121]):client.graceful_game_stop('owned-game',project,'game-1')
        self.assertEqual(client.calls,[('POST','/containers/owned-game/stop?t=0',None)])
        self.assertEqual(client.assertions,('owned-game',project,'game-1'))

    def test_game_stop_rechecks_ownership_before_timeout_completion(self):
        project='a'*32
        class Client(RecordingEngine):
            def exec_internal(self,*args):return '7 1000 DuneSandboxServ\n' if args[-1][0]=='ps' else ''
        client=Client({'io.dst.managed':'true','io.dst.project':'foreign','io.dst.component':'game-1'})
        with patch('engine.time.monotonic',side_effect=[0,121]):
            with self.assertRaises(engine.EngineError):client.graceful_game_stop('foreign-game',project,'game-1')
        self.assertFalse(any(call[0]=='POST' for call in client.calls))

    def test_tank_override_is_owned_hagga_only_and_keeps_official_reference_validation(self):
        project='a'*32; official='registry.funcom.com/funcom/self-hosting/seabass-server:2173753-0-shipping'; image='sha256:'+'b'*64
        class Client(RecordingEngine):
            def request(self,method,path,body=None,expected=None,timeout=30):
                if path.startswith('/networks/'):return {'Labels':{'io.dst.managed':'true','io.dst.project':project}}
                return super().request(method,path,body,expected,timeout)
        client=Client()
        with patch('regis_artifacts.inspect_compatibility_image',return_value={'Id':image}) as verify:
            client.create_component(project,'game-1',official,'dst-'+project+'-network',{},map_name='Survival_1',regis_image=image)
            verify.assert_called_once_with(client,project,official,image)
            spec=client.calls[-1][2];self.assertEqual(spec['Image'],image);self.assertEqual(spec['Labels']['io.dst.regis.image'],image)
        for reference,map_name in [('arbitrary/custom:tag','Survival_1'),(official,'DeepDesert_1')]:
            client=Client()
            with patch('regis_artifacts.inspect_compatibility_image') as verify,self.assertRaises(ValueError):
                client.create_component(project,'game-1',reference,'dst-'+project+'-network',{},map_name=map_name,regis_image=image)
            verify.assert_not_called();self.assertEqual(client.calls,[])

    def test_migration_reconciliation_binds_the_full_operation_and_backup_before_reusing_a_job(self):
        project='a'*32;operation='b'*32;image='registry.funcom.com/funcom/self-hosting/seabass-server-db-utils:fixture'
        existing={'Id':'owned-job','Config':{'Image':image,'Labels':{'io.dst.managed':'true','io.dst.project':project,'io.dst.component':'db-migrate','io.dst.operation':operation,'io.dst.script-sha256':engine.hashlib.sha256(b'script').hexdigest()},
            'Env':['DST_DATABASE_HOST=database','DST_BACKUP_NAME=backup.dump','DST_OPERATION_ID='+operation]}}
        class Client(RecordingEngine):
            def request(self,*args,**kwargs):return existing
        client=Client()
        self.assertEqual(client.create_migration_job(project,image,'network','state','database','script','backup-volume','backup.dump',operation=operation),'owned-job')
        existing['State']={'Status':'created'}
        with patch.object(client,'upload_component_files') as upload:
            client.create_migration_job(project,image,'network','state','database','script','backup-volume','backup.dump',operation=operation)
            upload.assert_called_once()
        with self.assertRaisesRegex(ValueError,'different operation'):client.create_migration_job(project,image,'network','state','database','script','backup-volume','other.dump',operation=operation)
        existing['Config']['Labels']['io.dst.operation']='c'*32
        with self.assertRaisesRegex(ValueError,'different operation'):client.create_migration_job(project,image,'network','state','database','script','backup-volume','backup.dump',operation=operation)
    def test_package_switch_job_has_no_network_or_project_credentials_and_only_an_owned_asset_mount(self):
        class Client(RecordingEngine):
            def request(self,method,path,body=None,expected=None,timeout=30):
                if path.startswith('/volumes/'):return {'Labels':{'io.dst.managed':'true','io.dst.component':'official-assets'}}
                if path.startswith('/images/'):return {'Id':'sha256:helper','Config':{'Labels':{'io.dst.asset-activator':'true'}}}
                self.created=body;return {'Id':'switch-job'}
        client=Client();client.create_asset_activation_job('a'*32,'b'*32,'c'*32,'120','activate','owned-assets')
        spec=client.created
        self.assertEqual(spec['User'],'10001:10001');self.assertEqual(spec['HostConfig']['NetworkMode'],'none')
        self.assertEqual(spec['HostConfig']['Mounts'],[{'Type':'volume','Source':'owned-assets','Target':'/srv/dst'}])
        self.assertEqual(len(spec['Env']),3);self.assertTrue(spec['HostConfig']['ReadonlyRootfs'])
        self.assertEqual(spec['HostConfig']['CapDrop'],['ALL'])
        with self.assertRaises(ValueError):client.create_asset_activation_job('a'*32,'b'*32,'../active','120','activate','owned-assets')
    def test_backup_cleanup_uses_verified_packaged_image_if_manager_image_disappears(self):
        project = 'a'*32
        client = engine.Engine()
        own = {'Image': 'sha256:old'}
        local = {'Id': 'sha256:packaged', 'Config': {'Labels': {'io.dst.backup-export-helper': '2'}}}
        volume = {'Labels': {'io.dst.managed': 'true', 'io.dst.project': project}}
        files = [{'name': 'backup-1-00000000.backup', 'sha256': '9'*64}]
        with patch.dict(engine.os.environ, {'HOSTNAME': 'manager'}), patch.object(client, 'inspect', return_value=own),              patch.object(client, 'request', side_effect=[volume, None, None, local, {'Id': 'job'}]) as request:
            self.assertEqual(client.create_backup_cleanup_job(project, files, 'b'*32), 'job')
            self.assertEqual(request.call_args.args[2]['Image'], local['Id'])
        with patch.object(client, 'request', side_effect=[None, {'Id': 'sha256:other'}]):
            with self.assertRaisesRegex(ValueError, 'backup storage helper is unavailable'):
                client.backup_storage_image(own)

    def test_an_expected_missing_resource_is_none_and_an_unexpected_404_is_an_error(self):
        class Response:
            status=404
            def read(self,*args):return b'{"message":"No such container"}'
        class Connection:
            def request(self,*args):pass
            def getresponse(self):return Response()
            def close(self):pass
        with patch.object(engine,'EngineConnection',return_value=Connection()):
            self.assertIsNone(engine.Engine().request('GET','/containers/absent/json',expected=(200,404)))
            with self.assertRaises(engine.EngineError):engine.Engine().request('GET','/containers/absent/json')
    def test_games_only_share_the_owned_user_settings_subdirectory(self):
        project='a'*32
        class SettingsEngine(RecordingEngine):
            def request(self,method,path,body=None,expected=None,timeout=30):
                self.calls.append((method,path,body))
                if path.startswith(('/networks/','/volumes/')):return {'Labels':{'io.dst.managed':'true','io.dst.project':project}}
                return {'Id':'owned-game'}
        client=SettingsEngine()
        volume={'name':'dst-'+project+'-game-1-saved','target':'/home/dune/server/DuneSandbox/Saved/UserSettings','subpath':'UserSettings'}
        def create(value):return client.create_component(project,'game-8','registry.funcom.com/funcom/self-hosting/seabass-server:test',
                              'dst-'+project+'-network',{},volumes=[value],map_name='DeepDesert_1')
        create(volume)
        spec=client.calls[-1][2]
        self.assertEqual(spec['HostConfig']['Mounts'][0]['VolumeOptions'],{'Subpath':'UserSettings'})
        for field,value in [('name','foreign-saved'),('target','/etc'),('subpath','../UserSettings')]:
            with self.assertRaises(ValueError):create({**volume,field:value})

    def test_map_reader_is_confined_to_its_owned_game_pid_namespace(self):
        project='a'*32
        class ReaderEngine(RecordingEngine):
            def request(self,method,path,body=None,expected=None,timeout=30):
                self.calls.append((method,path,body))
                if path.startswith('/containers/') and path.endswith('/json'):
                    return {'State':{'Status':'running'},'Config':{'Labels':{'io.dst.managed':'true','io.dst.project':project,'io.dst.component':'game-8'}}}
                if path.startswith('/volumes/'):return {'Labels':{'com.docker.compose.volume':'dst-map-control'}}
                if path.startswith('/images/'):return {'Config':{'Labels':{'io.dst.map-observer':'true'}}}
                if '/containers/create?' in path:return {'Id':'b'*64}
                return {}
        client=ReaderEngine();client.create_map_observer(project,8,'owned-game','preview_dst-map-control')
        spec=next(call[2] for call in client.calls if '/containers/create?' in call[1])
        self.assertEqual(spec['HostConfig']['NanoCpus'], engine.atlas_reader_quota())
        self.assertEqual(spec['HostConfig']['PidMode'],'container:owned-game')
        self.assertEqual(spec['HostConfig']['NetworkMode'],'none')
        self.assertTrue(spec['HostConfig']['ReadonlyRootfs'])
        self.assertEqual(spec['HostConfig']['CapDrop'],['ALL'])
        self.assertEqual([mount['Target'] for mount in spec['HostConfig']['Mounts']],['/control'])
        self.assertNotIn('/var/run/docker.sock',json.dumps(spec))

    def test_polar_reader_uses_the_owned_map_label_and_its_own_socket(self):
        project = 'a' * 32
        class PolarEngine(RecordingEngine):
            def request(self, method, path, body=None, expected=None, timeout=30):
                self.calls.append((method, path, body))
                if path.startswith('/containers/') and path.endswith('/json'):
                    return {'State': {'Status': 'running'}, 'Config': {'Labels': self.labels}}
                if path.startswith('/volumes/'):
                    return {'Labels': {'com.docker.compose.volume': 'dst-map-control'}}
                if path.startswith('/images/'):
                    return {'Config': {'Labels': {'io.dst.map-observer': 'true'}}}
                return {'Id': 'b' * 64}
        labels = {'io.dst.managed': 'true', 'io.dst.project': project, 'io.dst.component': 'game-38'}
        client = PolarEngine({**labels, 'io.dst.map': 'PolarCap_1'})
        client.create_map_observer(project, 38, 'polar-game', 'control', map_name='PolarCap_1')
        spec = next(body for method, path, body in client.calls if '/containers/create?' in path)
        self.assertEqual(spec['Env'], ['DST_MAP_PARTITION=polar'])
        self.assertEqual(spec['Labels']['io.dst.map'], 'PolarCap_1')
        self.assertEqual(spec['HostConfig']['PidMode'], 'container:polar-game')
        wrong_map = PolarEngine({**labels, 'io.dst.map': 'CB_Dungeon_TheFacility'})
        with self.assertRaises(engine.EngineError):
            wrong_map.create_map_observer(project, 38, 'other-game', 'control', map_name='PolarCap_1')
        self.assertFalse(any(method == 'POST' for method, _, _ in wrong_map.calls))

    def test_map_reader_cannot_join_a_foreign_game_or_an_arbitrary_partition(self):
        client=RecordingEngine({'io.dst.managed':'true','io.dst.project':'foreign','io.dst.component':'game-8'})
        with self.assertRaises(engine.EngineError):client.create_map_observer('a'*32,8,'foreign-game','control')
        with self.assertRaises(ValueError):client.create_map_observer('a'*32,35,'game','control')
        self.assertFalse(any(call[0]=='POST' for call in client.calls))

    def test_foreign_and_unlabelled_containers_cannot_be_changed(self):
        for labels in [{}, {'io.dst.managed':'true','io.dst.project':'other'}]:
            client=RecordingEngine(labels)
            with self.assertRaises(engine.EngineError): client.lifecycle('existing-user-server', 'a'*32, 'stop')
            self.assertEqual([call[0] for call in client.calls], ['GET'])

    def test_only_typed_lifecycle_operations_are_supported(self):
        client=RecordingEngine()
        with self.assertRaises(ValueError): client.lifecycle('x','a'*32,'exec')
        self.assertEqual(client.calls,[])

    def test_component_and_identifier_checks_fail_closed(self):
        client=RecordingEngine({'io.dst.managed':'true','io.dst.project':'a'*32,'io.dst.component':'game'})
        with self.assertRaises(engine.EngineError): client.assert_owned('own','a'*32,'postgres')
        with self.assertRaises(ValueError): engine.Engine().inspect('../foreign/stop')

    def test_database_creation_is_namespaced_loopback_only_and_preserves_volumes(self):
        project='a'*32
        client=RecordingEngine({'io.dst.managed':'true','io.dst.project':project})
        result=client.create_database(project,'registry.funcom.com/funcom/self-hosting/igw-postgres:17-test',18932,'x'*48)
        spec=next(call[2] for call in client.calls if '/containers/create?' in call[1])
        self.assertEqual(spec['Labels']['io.dst.project'],project)
        self.assertEqual(spec['HostConfig']['PortBindings']['5432/tcp'][0]['HostIp'],'127.0.0.1')
        self.assertNotIn('AutoRemove',spec['HostConfig'])
        self.assertTrue(result['volume'].startswith('dst-'+project))
        self.assertFalse(any(call[0]=='DELETE' for call in client.calls))

    def test_arbitrary_images_ports_and_project_ids_are_rejected_before_docker(self):
        client=RecordingEngine()
        for project,image,port in [('bad','registry.funcom.com/funcom/self-hosting/igw-postgres:x',18932),
                                   ('a'*32,'attacker/image:latest',18932),
                                   ('a'*32,'registry.funcom.com/funcom/self-hosting/igw-postgres:x',True)]:
            with self.assertRaises(ValueError): client.create_database(project,image,port,'x'*48)
        self.assertEqual(client.calls,[])

    def test_existing_foreign_volume_is_rejected_without_mutation(self):
        class ForeignVolume(RecordingEngine):
            def request(self,method,path,body=None,expected=None):
                self.calls.append((method,path,body))
                return {'Name':'dst-'+'a'*32+'-postgres','Labels':{'io.dst.project':'foreign'}}
        client=ForeignVolume()
        with self.assertRaises(engine.EngineError):client.ensure_owned_volume('dst-'+'a'*32+'-postgres','a'*32,'postgres')
        self.assertEqual([call[0] for call in client.calls],['GET'])

    def test_core_component_rejects_host_network_and_foreign_image(self):
        client=RecordingEngine()
        for image,host in [('attacker/image:latest',False),('registry.funcom.com/funcom/self-hosting/seabass-server-rabbitmq:test',True)]:
            with self.assertRaises(ValueError):
                client.create_component('a'*32,'rmq-game',image,'dst-'+'a'*32+'-network',{},host_network=host)
        self.assertEqual(client.calls,[])

    def test_backup_jobs_reject_arbitrary_images_names_and_storage_before_mutation(self):
        client=RecordingEngine()
        project='a'*32
        arguments={'project':project,'image':'registry.funcom.com/funcom/self-hosting/seabass-server-db-utils:test',
                   'network':'dst-'+project+'-network','state_volume':'own-private-state','backup_volume':'dst-'+project+'-backups',
                   'script':'fixed job','mode':'create','name':'backup-12345678-abcdef12.dump'}
        for replacement in [{'image':'attacker/image:latest'},{'name':'../other.dump'},
                            {'backup_volume':'existing-redblink-data'},{'mode':'exec'},{'network':'foreign-network'},
                            {'mode':'verify','expected_sha':'not-a-checksum'}]:
            with self.assertRaises(ValueError):client.create_backup_job(**{**arguments,**replacement})
        self.assertEqual(client.calls,[])

    def test_game_heartbeats_are_fresh_and_return_no_login_or_player_identity(self):
        now=time.time()
        messages=[{'partitionId':1,'serverId':'A'*22,'reportTimestamp':now-5,'ready':True,'players':[{'name':'private-player','id':'private-id'}],'loginPassword':'private-password'},
                  {'partitionId':2,'reportTimestamp':now-100,'ready':True,'players':[]},
                  {'partitionId':3,'reportTimestamp':now-2,'ready':'false','players':[]}]
        data='\n'.join('Received server state: '+json.dumps(message) for message in messages).encode()
        raw=bytes([1,0,0,0])+struct.pack('>I',len(data))+data
        class Response:
            status=200
            def read(self,*args):return raw
        class Connection:
            def request(self,*args):pass
            def getresponse(self):return Response()
            def close(self):pass
        client=RecordingEngine({'io.dst.managed':'true','io.dst.project':'a'*32,'io.dst.component':'director'})
        with patch.object(engine,'EngineConnection',Connection):result=client.game_heartbeats('own','a'*32)
        self.assertEqual(set(result),{1})
        self.assertTrue(result[1]['ready']);self.assertEqual(result[1]['players'],1)
        self.assertEqual(result[1]['serverId'],'A'*22)
        self.assertNotIn('private-',json.dumps(result))

    def test_map_admission_memory_is_owned_current_working_set_and_unknown_is_not_zero(self):
        client=RecordingEngine({'io.dst.managed':'true','io.dst.project':'a'*32,'io.dst.component':'game-1'})
        with patch.object(client,'assert_owned'),patch.object(client,'request',return_value={'memory_stats':{'usage':1024,'stats':{'inactive_file':128}}}):
            self.assertEqual(client.component_memory_usage('own','a'*32,'game-1'),896)
        with patch.object(client,'assert_owned'),patch.object(client,'request',return_value={}):
            with self.assertRaisesRegex(engine.EngineError,'could not be verified'):
                client.component_memory_usage('own','a'*32,'game-1')

    def test_running_components_cannot_be_retired_or_deleted_for_an_update(self):
        class Running(RecordingEngine):
            def inspect(self,identifier):return {'Config':{'Labels':self.labels},'State':{'Status':'running'}}
        client=Running({'io.dst.managed':'true','io.dst.project':'a'*32,'io.dst.component':'game-1'})
        with self.assertRaises(engine.EngineError):client.retire_game_container('own','a'*32,'game-1')
        self.assertEqual(client.calls,[])


class CpuAllocationTests(unittest.TestCase):
    def test_cpu_update_is_owned_and_read_back(self):
        class Client(engine.Engine):
            def __init__(self):self.config={'NanoCpus':0};self.calls=[]
            def assert_owned(self,identifier,project,component):return {'HostConfig':self.config}
            def request(self,method,path,body):self.calls.append((method,path,body));self.config.update(body)
        client=Client();client.set_component_cpu('owned','a'*32,'game-1',1.5)
        self.assertEqual(client.calls,[('POST','/containers/owned/update',{'CpuPeriod':100_000,'CpuQuota':150_000})])
        client.set_component_cpu('owned','a'*32,'game-1',None)
        self.assertEqual(client.calls[-1],('POST','/containers/owned/update',{'CpuPeriod':100_000,'CpuQuota':-1}))
        client.set_component_cpu('owned','a'*32,'game-1',.5)
        self.assertEqual(client.config['CpuQuota'],50_000)
        for value in [True,0,float('nan'),float('inf')]:
            with self.assertRaises(ValueError):client.set_component_cpu('owned','a'*32,'game-1',value)

    def test_legacy_nano_cpu_caps_are_not_silently_reported_as_cleared(self):
        class Client(engine.Engine):
            def assert_owned(self,*args):return {'HostConfig':{'NanoCpus':500_000_000}}
            def request(self,*args):raise AssertionError('Cannot clear a legacy NanoCpus cap in place.')
        with self.assertRaisesRegex(engine.EngineError,'legacy CPU cap'):Client().set_component_cpu('owned','a'*32,'game-1',None)

    def test_failed_readback_is_not_reported_as_success(self):
        class Client(engine.Engine):
            def assert_owned(self,*args):return {'HostConfig':{'NanoCpus':0}}
            def request(self,*args):return {}
        with self.assertRaisesRegex(engine.EngineError,'verified'):Client().set_component_cpu('owned','a'*32,'game-1',1)


if __name__=='__main__': unittest.main()
