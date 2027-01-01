import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
import threading
import time
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).parent))
import manager


class FakeEngine:
    def __init__(self): self.creates=0; self.execs=[]; self.health='healthy'
    def ensure_package_image(self,*args): pass
    def create_database(self,*args): self.creates+=1; raise RuntimeError('ambiguous engine outcome')
    def assert_owned(self,*args): return {'State':{'Status':'running','Health':{'Status':self.health}}}
    def exec_internal(self,*args): self.execs.append(args); return ''


class ManagerTests(unittest.TestCase):
    def test_map_reader_pool_resizes_before_adding_each_map(self):
        engine=Mock(spec=manager.Engine)
        engine.inspect.return_value={'Mounts':[{'Destination':'/map-control','Type':'volume','Name':'control'}]}
        engine.request.return_value={'Id':'image'}
        engine.assert_owned.return_value={'Image':'image','State':{'Status':'running','StartedAt':'now'}}
        actions=[]
        def create(project,number,game,control,*,map_name,readers):
            actions.append(('create',number,readers))
            return 'reader-'+str(number)
        engine.create_map_observer.side_effect=create
        engine.resize_map_observer.side_effect=lambda identifier,project,n,count:actions.append(('resize',n,count))
        state={'id':'project','services':{},'worldPlan':{'games':[{'partition':38,'map':'PolarCap_1'}]}}
        with patch.object(manager,'save'),patch.object(manager,'public_state'),patch.dict(manager.os.environ,HOSTNAME='manager'):
            for number in (1,8,38):
                state['services']['game-'+str(number)]={'id':str(number)}
                manager.prepare_map_observers(state,engine)
        self.assertEqual(actions,[('create',1,1),('resize',1,2),('create',8,2),
                                  ('resize',1,3),('resize',8,3),('create',38,3)])
        engine.remove_map_observer.assert_not_called()
        self.assertTrue(all(call.args[-1]=='start' for call in engine.lifecycle.call_args_list))

    def test_missing_report_recovery_and_update_message(self):
        state={'operation':{'action':'services.start','phase':'running'},
               'worldPlan':{'maps':[{'map':'Overmap','partitions':[2]}]}}
        status={'database':{'health':'healthy'},'connectionServices':[],
                'services':[{'component':key,'state':'running'} for key in ('game-2','director','text-router')]}
        def wait(_):
            with self.assertRaisesRegex(manager.OperationBusyError,'Overmap'):
                manager.dispatch({'action':'portal-update.reserve','id':'b'*32},FakeEngine())
            status['services'][0]['gameReady']=True
        with patch.object(manager,'save'), patch.object(manager,'project_state',return_value=state), patch.object(manager,'public_state',return_value=status), patch.object(manager.resource_policy,'host_capacity',return_value={'availableBytes':8*1024**3}), patch.object(manager.time,'sleep',side_effect=wait):
            manager.wait_for_maintenance_map(state,FakeEngine(),2)
        self.assertNotIn('waitingForMap',state['operation'])

    def test_parallel_game_stop_waits_for_every_map_before_infrastructure(self):
        maps = {'game-1','game-2','game-38'}
        state = {'id':'project', 'desiredState':'running', 'memoryBalancingEnabled':True,
                 'services':{name:{'id':name} for name in [*maps,'director','gateway']}}
        barrier = threading.Barrier(len(maps), timeout=3)
        finished = set()
        def stop(identifier, project, action):
            self.assertEqual((project,action), ('project','stop'))
            self.assertEqual(state['desiredState'], 'stopped')
            if identifier in maps:
                barrier.wait()
                finished.add(identifier)
            else:
                self.assertEqual(finished, maps)
        engine = Mock()
        engine.lifecycle.side_effect = stop
        with patch.object(manager,'save'), patch.object(manager,'public_state'):
            manager.stop_services(state,engine)
        self.assertEqual(engine.lifecycle.call_count, 5)

    def test_failed_map_stop_still_attempts_peers_and_preserves_dependencies(self):
        state = {'id':'project','services':{name:{'id':name} for name in ['game-1','game-2','director']}}
        engine = Mock()
        def stop(identifier, project, action):
            if identifier == 'game-1':
                raise RuntimeError('shutdown failed')
        engine.lifecycle.side_effect = stop
        with patch.object(manager,'save'), self.assertRaisesRegex(RuntimeError,'shutdown failed'):
            manager.stop_services(state,engine)
        self.assertCountEqual([call.args[0] for call in engine.lifecycle.call_args_list], ['game-1','game-2'])

    def test_status_keeps_interrupted_cleanup_visible_without_dispatching_deletion(self):
        state = {'id': 'a'*32, 'phase': 'database-ready', 'backupCleanup': {'id': 'b'*32, 'phase': 'preparing'}}
        engine = Mock(spec=manager.Engine)
        with patch.object(manager, 'project_state', return_value=state), patch.object(manager, 'save') as save,              patch.object(manager.asset_updates, 'observe_stage', return_value=(None, False)):
            metadata = manager.dispatch({'action': 'status'}, engine)
            self.assertEqual(metadata['phase'], 'database-ready')
            self.assertEqual(metadata['backupCleanup']['phase'], 'failed')
            self.assertIn('Database', metadata['backupCleanup']['error'])
            self.assertEqual(state['backupCleanup']['id'], 'b'*32)
            manager.dispatch({'action': 'status'}, engine)
            save.assert_called_once_with(state)
        engine.create_backup_cleanup_job.assert_not_called()
        engine.lifecycle.assert_not_called()

    def test_status_keeps_uncertain_cleanup_jobs_journaled(self):
        for failure in (manager.EngineError('lost job'), OSError('daemon unavailable'), None):
            with self.subTest(failure=failure):
                state = {'id': 'a'*32, 'backupCleanup': {'job': 'owned-job', 'phase': 'running'}}
                engine = Mock(spec=manager.Engine)
                engine.assert_owned.side_effect = failure
                engine.assert_owned.return_value = {'State': {'Status': 'created'}}
                with patch.object(manager, 'save') as save:
                    manager.observe_backup_cleanup(state, engine)
                    save.assert_called_once_with(state)
                self.assertEqual(state['backupCleanup']['phase'], 'failed')
                self.assertEqual(state['backupCleanup']['job'], 'owned-job')
                engine.lifecycle.assert_not_called()

    def test_backup_names_preserve_the_world_and_download_identity(self):
        world = 'sh-coastal-abcdef'
        first_name = world + '-20260101-000000.backup'
        state = {'worldId': world, 'backups': {}}
        self.assertEqual(manager.next_backup_name(state, 1767225600), first_name)
        for name in (first_name, 'backup-12345678-abcdef12.dump'):
            state['backups']['one'] = {'name': name, 'phase': 'completed',
                                       'export': {'id': 'a' * 32, 'phase': 'completed'}}
            with patch.object(manager, 'project_state', return_value=state):
                result = manager.dispatch({'action': 'backups.export.filename', 'id': 'a' * 32})
                self.assertEqual(result['filename'], name.removesuffix('.dump') + '.backup'
                                 if name.endswith('.dump') else name)
                with self.assertRaises(ValueError):
                    manager.dispatch({'action': 'backups.export.filename', 'id': 'b' * 32})
            if name == first_name:
                self.assertEqual(manager.next_backup_name(state, 1767225600),
                                 world + '-20260101-000001.backup')

    def test_portal_update_reservation_blocks_world_changes_until_matching_release(self):
        state={'id':'a'*32,'desiredState':'stopped'}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save'),patch.object(manager,'public_state',return_value={'services':[],'backups':[]}):
            self.assertTrue(manager.dispatch({'action':'portal-update.reserve','id':'b'*32},FakeEngine())['reserved'])
            with self.assertRaises(manager.OperationBusyError):manager.dispatch({'action':'services.start'},FakeEngine())
            self.assertFalse(manager.dispatch({'action':'portal-update.release','id':'c'*32},FakeEngine())['released'])
            self.assertTrue(manager.dispatch({'action':'portal-update.release','id':'b'*32},FakeEngine())['released'])
            self.assertNotIn('portalUpdate',state)

    def test_portal_update_keeps_running_battlegroup_and_map_targets_unchanged(self):
        state={'id':'a'*32,'desiredState':'running','mapTargets':{'game-1':'running','game-2':'stopped'}}
        engine=FakeEngine()
        metadata={'services':[{'component':'game-1','state':'running'}],'backups':[]}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save'),patch.object(manager,'public_state',return_value=metadata):
            self.assertTrue(manager.dispatch({'action':'portal-update.reserve','id':'b'*32},engine)['reserved'])
            self.assertEqual(state['desiredState'],'running')
            self.assertEqual(state['mapTargets'],{'game-1':'running','game-2':'stopped'})
            self.assertEqual(engine.execs,[])
            self.assertTrue(manager.dispatch({'action':'portal-update.release','id':'b'*32},engine)['released'])

    def test_portal_update_refuses_backups_and_concurrent_maintenance(self):
        states=[{'portalUpdate':'c'*32},{'operation':{'phase':'running'}},{},{}]
        metadata=[{}, {}, {'backups':[{'phase':'preparing'}]}, {'backups':[{'phase':'running'}]}]
        for state,observed in zip(states,metadata):
            with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save') as save,patch.object(manager,'public_state',return_value=observed):
                with self.assertRaises(manager.OperationBusyError):manager.dispatch({'action':'portal-update.reserve','id':'b'*32},FakeEngine())
                save.assert_not_called()

    def test_boot_recovery_uses_guarded_start_only_for_saved_running_world(self):
        state={'id':'a'*32,'desiredState':'running','worldPlan':{'maps':[{'partitions':[1,2],'initialReplicas':1}]},
               'services':{'director':{'id':'director'},'game-1':{'id':'one'},'game-2':{'id':'two'}},
               'mapTargets':{'game-2':'stopped'},'operation':{'phase':'completed'}}
        engine=Mock(spec=manager.Engine);engine.assert_owned.return_value={'State':{'Status':'exited'}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'dispatch') as dispatch:
            self.assertTrue(manager.resume_requested_services(engine))
            dispatch.assert_called_once_with({'action':'services.start'},engine,resume_running_only=True)
        engine.assert_owned.assert_called_once_with('director','a'*32,'director')
        for desired,phase in [('stopped','completed'),('running','running'),('running','interrupted'),('running','failed')]:
            state['desiredState']=desired;state['operation']['phase']=phase
            with patch.object(manager,'project_state',return_value=state),patch.object(manager,'dispatch') as dispatch:
                self.assertFalse(manager.resume_requested_services(engine));dispatch.assert_not_called()

    def test_boot_recovery_does_not_restart_healthy_world_or_manually_stopped_map(self):
        state={'id':'a'*32,'desiredState':'running','worldPlan':{'maps':[{'partitions':[1,2],'initialReplicas':1}]},
               'services':{'director':{'id':'director'},'game-1':{'id':'one'},'game-2':{'id':'two'}},'mapTargets':{'game-2':'stopped'}}
        engine=Mock(spec=manager.Engine);engine.assert_owned.return_value={'State':{'Status':'running'}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'dispatch') as dispatch:
            self.assertFalse(manager.resume_requested_services(engine));dispatch.assert_not_called()
        self.assertEqual([call.args[0] for call in engine.assert_owned.call_args_list],['director','one'])

    def test_boot_dispatch_rechecks_stop_under_the_operation_lock(self):
        state={'id':'a'*32,'desiredState':'stopped','operation':{'phase':'completed'}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'public_state',return_value=state),patch.object(manager,'save') as save,patch.object(manager.threading,'Thread') as thread:
            self.assertIs(manager.dispatch({'action':'services.start'},FakeEngine(),resume_running_only=True),state)
            save.assert_not_called();thread.assert_not_called()

    def test_diagnostics_scope_is_accepted_by_the_persisted_export_dispatcher(self):
        state={'id':'a'*32,'phase':'new'}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save'),patch.object(manager,'public_state',return_value=state),patch.object(manager.threading,'Thread') as thread:
            manager.dispatch({'action':'logs.export','scope':'diagnostics'},FakeEngine())
            self.assertEqual(state['operation']['action'],'logs.export');thread.return_value.start.assert_called_once()
        with patch.object(manager,'project_state',return_value={'id':'a'*32,'phase':'new'}),patch.object(manager,'save') as save,patch.object(manager.threading,'Thread') as thread:
            with self.assertRaises(ValueError):manager.dispatch({'action':'logs.export','scope':'arbitrary'},FakeEngine())
            save.assert_not_called();thread.assert_not_called()

    def test_cold_database_starts_existing_owned_container_then_waits_for_health(self):
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.side_effect=[
            {'State':{'Status':'exited','Health':{'Status':'healthy'}}},
            {'State':{'Status':'running','Health':{'Status':'starting'}}},
            {'State':{'Status':'running','Health':{'Status':'healthy'}}}]
        state={'id':'a'*32,'phase':'database-ready','database':{'id':'existing-db'}}
        with patch.object(manager.time,'sleep'):
            manager.ensure_database_ready(state,engine)
        engine.lifecycle.assert_called_once_with('existing-db','a'*32,'start')
        self.assertEqual(engine.assert_owned.call_count,3)
        engine.create_database.assert_not_called();engine.exec_internal.assert_not_called()
        self.assertNotIn('desiredState',state)

    def test_ready_database_is_not_restarted_and_unmigrated_database_is_not_started(self):
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.return_value={'State':{'Status':'running','Health':{'Status':'healthy'}}}
        state={'id':'a'*32,'phase':'database-ready','database':{'id':'existing-db'}}
        manager.ensure_database_ready(state,engine)
        state['phase']='database-migration-failed'
        with self.assertRaisesRegex(ValueError,'setup and migration'):manager.ensure_database_ready(state,engine)
        engine.lifecycle.assert_not_called();engine.exec_internal.assert_not_called()

    def test_failed_or_slow_database_does_not_authorize_maps_or_reinitialize_storage(self):
        state={'id':'a'*32,'phase':'database-ready','database':{'id':'existing-db'},'desiredState':'stopped'}
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.side_effect=[{'State':{'Status':'exited'}},{'State':{'Status':'exited'}}]
        with self.assertRaisesRegex(ValueError,'stopped during startup'):manager.ensure_database_ready(state,engine)
        engine.assert_owned.side_effect=None
        engine.assert_owned.return_value={'State':{'Status':'running','Health':{'Status':'unhealthy'}}}
        with self.assertRaisesRegex(ValueError,'did not become ready'):manager.ensure_database_ready(state,engine,timeout=0)
        engine.lifecycle.assert_called_once_with('existing-db','a'*32,'start')
        engine.create_database.assert_not_called();engine.exec_internal.assert_not_called()
        self.assertEqual(state['desiredState'],'stopped')

    def test_regis_payload_requires_booleans_before_journaling_or_thread_dispatch(self):
        for payload in ({}, {'enabled':'true'}, {'enabled':1}, {'enabled':True,'acknowledgeStoredTanks':'false'}):
            state={'id':'a'*32}
            with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save') as save,patch.object(manager.threading,'Thread') as thread:
                with self.assertRaisesRegex(ValueError,'JSON booleans'):
                    manager.dispatch({'action':'regis.set',**payload},FakeEngine())
                save.assert_not_called();thread.assert_not_called();self.assertNotIn('operation',state)

    def test_pending_regis_change_blocks_other_mutations_but_allows_status_reads(self):
        state={'id':'a'*32,'pendingRegisChange':{'id':'pending'}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager.regis_compatibility,'status',return_value={'pending':True}),patch.object(manager,'save') as save:
            self.assertTrue(manager.dispatch({'action':'regis.status'},FakeEngine())['pending'])
            for action in ('services.start','services.restart','maps.start','updates.apply','settings.write','resources.set'):
                with self.assertRaisesRegex(ValueError,'pending Tank change'):
                    manager.dispatch({'action':action},FakeEngine())
            save.assert_not_called()

    def test_running_file_browser_remains_available_without_reprovisioning(self):
        for guard in ({'operation':{'phase':'running','action':'services.restart'}},
                      {'operation':{'phase':'running','action':'maps.restart'}},
                      {'pendingResourceChange':{'map':'Survival_1'}},
                      {'restore':{'phase':'recovery-required'}}):
            state={'id':'a'*32,**guard}
            with patch.object(manager,'project_state',return_value=state),patch.object(manager.file_browser,'endpoint',return_value={'available':True,'port':29782}) as endpoint,patch.object(manager,'prepare_file_browser') as prepare:
                self.assertEqual(manager.dispatch({'action':'files.endpoint'},FakeEngine())['port'],29782)
                with self.assertRaises(ValueError):manager.dispatch({'action':'files.open'},FakeEngine())
                self.assertEqual(endpoint.call_count,1);prepare.assert_not_called()

    def test_open_prepares_only_the_file_helper_then_returns_verified_endpoint(self):
        with patch.object(manager,'project_state',return_value={'id':'a'*32}),patch.object(manager,'prepare_file_browser') as prepare,patch.object(manager.file_browser,'endpoint',return_value={'available':True,'port':29782}) as endpoint:
            engine=FakeEngine();reply=manager.dispatch({'action':'files.open'},engine)
            self.assertEqual(reply['port'],29782);prepare.assert_called_once();endpoint.assert_called_once()
            self.assertEqual(engine.execs,[])

    def test_file_helper_waits_for_health_without_touching_game_lifecycle(self):
        state={'id':'a'*32,'profile':{'gamePortBase':28777}}
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.side_effect=[{'State':{'Status':'running','Health':{'Status':'starting'}}},
                                         {'State':{'Status':'running','Health':{'Status':'healthy'}}}]
        with patch.object(manager.file_browser,'saved_mounts',return_value=[]),patch.object(manager.file_browser,'create',return_value='browser'),patch.object(manager,'save'),patch.object(manager.time,'sleep'):
            manager.prepare_file_browser(state,engine)
        engine.lifecycle.assert_called_once_with('browser',state['id'],'start')
        self.assertEqual(state['fileBrowser']['baseUrl'],manager.file_browser.BASE_URL)

    def test_legacy_file_helper_is_stopped_and_retained_while_saved_and_database_mounts_survive(self):
        mounts=[{'Source':'owned-saved','Target':'/srv'}]
        state={'id':'a'*32,'profile':{'gamePortBase':28777},'fileBrowser':{'id':'old','mounts':mounts,'port':29782}}
        engine=Mock(spec=manager.Engine);engine.assert_owned.return_value={'State':{'Status':'running','Health':{'Status':'healthy'}}}
        with patch.object(manager.file_browser,'saved_mounts',return_value=mounts),patch.object(manager.file_browser,'create',return_value='new') as create,patch.object(manager,'save'):
            manager.prepare_file_browser(state,engine)
        self.assertEqual(engine.lifecycle.call_args_list[0].args,('old',state['id'],'stop'))
        self.assertEqual(engine.lifecycle.call_args_list[1].args,('new',state['id'],'start'))
        self.assertEqual(engine.request.call_count,1);self.assertIn('/rename?',engine.request.call_args.args[1])
        create.assert_called_once_with(state,engine,mounts)

    def test_journal_write_is_synced_before_replacing_the_previous_record(self):
        target=self.root/'journal.json';target.write_text('previous')
        with patch.object(manager.os,'fsync',side_effect=OSError('qualification sync failure')):
            with self.assertRaisesRegex(OSError,'sync failure'):manager.atomic(target,'candidate')
        self.assertEqual(target.read_text(),'previous')
        manager.atomic(target,'candidate')
        self.assertEqual(target.read_text(),'candidate')

    def test_pending_container_does_not_get_an_age_before_first_start(self):
        state = {'id': 'a'*32, 'phase': 'new', 'services': {'game-2': {'id': 'pending', 'phase': 'prepared'}}}
        engine = Mock(spec=manager.Engine)
        engine.assert_owned.return_value = {
            'State': {'Status': 'created', 'StartedAt': '0001-01-01T00:00:00Z'}
        }
        status = manager.public_state(state, engine, observe=False)
        self.assertNotIn('startedAt', status['services'][0])

    def test_active_operation_status_does_not_persist_a_stale_copy_when_staging_finishes(self):
        state={'id':'a'*32,'phase':'new','operation':{'id':'owned','phase':'running'}}
        with patch.object(manager.asset_updates,'observe_stage',return_value=({'phase':'ready'},True)),patch.object(manager,'save') as save:
            manager.public_state(state,FakeEngine())
        save.assert_not_called()

    def test_update_restore_keeps_the_management_maintenance_guard_until_its_parent_finishes(self):
        state=manager.project_state();state['restore']={'id':'a'*32,'name':'backup-fixture.dump','job':'owned','resume':False,'keepMaintenance':True}
        config=self.root/'config';config.mkdir();(config/'docker-maintenance.json').write_text('{"active":true}')
        engine=Mock(spec=manager.Engine);engine.assert_owned.return_value={'State':{'Status':'exited','ExitCode':0}}
        engine.backup_report.return_value={'operationId':'a'*32,'target':'dune','name':'backup-fixture.dump','phase':'completed','ok':True}
        with patch.object(manager,'CONFIG',config),patch.object(manager,'public_state',return_value={}):manager.finish_restore(state,engine)
        self.assertTrue(json.loads((config/'docker-maintenance.json').read_text())['active'])
        self.assertEqual(state['restore']['phase'],'completed')

    def test_unpublished_start_refuses_a_running_gateway_without_stopping_it(self):
        state={'id':'a'*32,'services':{'gateway':{'id':'owned'}}};engine=Mock(spec=manager.Engine)
        engine.assert_owned.return_value={'State':{'Status':'running'}}
        with self.assertRaisesRegex(ValueError,'Stop the gateway'):manager.start_services(state,engine,publish_gateway=False)
        engine.lifecycle.assert_not_called()

    def test_staged_start_orders_core_optional_and_deep_desert_with_existing_swap(self):
        from contextlib import ExitStack
        gib = manager.resource_policy.GIB
        state = {'id': 'a'*32, 'services': {
            name: {'id': name, 'phase': 'prepared'}
            for name in ('gateway','director','text-router','game-1','game-2','game-41','game-8')},
            'memorySwap': {'enabled': True, 'perServerGiB': 2},
            'memoryBalancingEnabled': True,
            'worldPlan': {'maps': [
                {'map': 'DeepDesert_1', 'partitions': [8], 'initialReplicas': 1, 'memoryBytes': 14*gib},
                {'map': 'Survival_1', 'partitions': [1], 'initialReplicas': 1, 'memoryBytes': 12*gib},
                {'map': 'Overmap', 'partitions': [2], 'initialReplicas': 1, 'memoryBytes': 2*gib},
                {'map': 'PolarCap_1', 'partitions': [41], 'initialReplicas': 1, 'memoryBytes': 4*gib},
                {'map': 'AnotherDynamicMap', 'partitions': [99], 'initialReplicas': 0, 'memoryBytes': 4*gib}]}}
        engine = Mock(spec=manager.Engine)
        engine.assert_owned.return_value = {'State': {'Status': 'exited'}}
        starts = []
        engine.lifecycle.side_effect = lambda name, _, action: starts.append((name, action))
        with ExitStack() as patches:
            for name in ('prepare_connections','prepare_director_login','ensure_database_ready',
                         'wait_for_update_queues','prepare_map_observers','prepare_file_browser',
                         'prepare_settings_service','public_state'):
                patches.enter_context(patch.object(manager, name))
            patches.enter_context(patch.object(manager, 'repair_startup_partitions',
                side_effect=lambda *_: starts.append(('partitions', 'verified'))))
            patches.enter_context(patch.object(manager.director_settings,'deploy_before_start'))
            patches.enter_context(patch.object(manager.regis_compatibility,'assert_prepared_images'))
            patches.enter_context(patch.object(manager.resource_policy, 'host_capacity', side_effect=[
                {'availableBytes': 6*gib, 'swapFreeBytes': gib}, {'availableBytes': 12*gib, 'swapFreeBytes': 3*gib},
                {'availableBytes': 10*gib, 'swapFreeBytes': 0}, {'availableBytes': 18*gib, 'swapFreeBytes': 0}]))
            patches.enter_context(patch.object(manager, 'wait_for_maintenance_map',
                side_effect=lambda _, __, partition: starts.append((f'game-{partition}', 'ready'))))
            with patch.object(manager, 'save'):
                manager.start_services(state, engine)
                cascade = starts.copy()
                starts.clear()
                state['mapStartup'] = 'parallel'
                with patch.object(manager.resource_policy, 'host_capacity', return_value={'availableBytes':64*gib}):
                    manager.start_services(state, engine)
                self.assertEqual([name for name, action in starts if name.startswith('game-') and action == 'start'],
                                 ['game-1','game-2','game-8','game-41'])
                self.assertFalse(any(action == 'ready' for _, action in starts))
                state.update(mapStartup='cascading', memoryBalancingEnabled=False)
                starts.clear()
                with patch.object(manager.resource_policy, 'host_capacity', return_value={'availableBytes':64*gib, 'swapFreeBytes':0}):
                    manager.start_services(state, engine)
                self.assertEqual(starts, cascade)
        self.assertEqual(starts,[('partitions','verified'),('text-router','start'),('director','start'),('game-2','start'),
                                 ('game-2','ready'),('game-1','start'),('game-1','ready'),('gateway','start'),
                                 ('game-41','start'),('game-41','ready'),('game-8','start'),('game-8','ready')])

    def test_startup_repairs_sparse_partition_ids_without_rewriting_existing_maps(self):
        rows = [
            {'id': identifier, 'map': name, 'dimension': 0, 'definition': {}, 'blocked': False}
            for identifier, name in ((1, 'Survival_1'), (41, 'PolarCap_1'), (99, 'FutureMap'))
        ]
        state = {'id': 'a'*32, 'database': {'id': 'db'}, 'worldPlan': {'templateSha256': 'fixture'},
                 'partitionPlan': {'sha256': 'fixture', 'rows': rows}}
        engine = Mock(spec=manager.Engine)
        engine.exec_internal.return_value = '[[1,"Survival_1",0,false]]'
        manager.repair_startup_partitions(state, engine)
        self.assertIn("VALUES(41,'PolarCap_1'", engine.exec_internal.call_args.args[3][-1])
        self.assertIn("VALUES(99,'FutureMap'", engine.exec_internal.call_args.args[3][-1])
        self.assertIn('ON CONFLICT(partition_id) DO NOTHING', engine.exec_internal.call_args.args[3][-1])
        engine.exec_internal.reset_mock()
        engine.exec_internal.return_value = '[[1,"Survival_1",0,false],[41,"PolarCap_1",0,false],[99,"FutureMap",0,false]]'
        manager.repair_startup_partitions(state, engine)
        engine.exec_internal.assert_called_once()

    def test_picker_uses_retained_deep_desert_rows_from_a_restored_world(self):
        rows = [{'id': 8, 'map': manager.DESERT, 'dimension': 0, 'blocked': False}]
        state = {'id': 'a'*32, 'database': {'id': 'db'},
                 'worldPlan': {'templateSha256': 'fixture', 'games': [{'partition': 2, 'map': 'Overmap'}]},
                 'partitionPlan': {'sha256': 'fixture', 'rows': rows},
                 'services': {'game-2': {'id': 'overmap'}}}
        engine = Mock(spec=manager.Engine)
        engine.assert_owned.return_value = {'State': {'Status': 'exited'}}
        for saved, expected in (([[8, manager.DESERT, 0, False]], b'0'),
                                ([[8, manager.DESERT, 0, False], [39, manager.DESERT, 1, True]], b'1'),
                                ([[8, manager.DESERT, 0, False], [39, manager.DESERT, 1, False]], b'0')):
            with self.subTest(saved=saved):
                engine.exec_internal.reset_mock()
                engine.exec_internal.return_value = json.dumps(saved)
                manager.repair_startup_partitions(state, engine)
                manager.apply_sietch_name(state, engine, 2)
                self.assertEqual(engine.upload_component_files.call_args.args[3]['dst-direct-deep-desert']['data'],
                                 expected)
                engine.exec_internal.assert_called_once()

    def test_existing_director_gets_a_stable_private_signing_secret_before_start(self):
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.return_value={'State':{'Status':'exited'}}
        state={'id':'a'*32,'worldId':'sh-test-first','services':{'director':{'id':'existing'}}}
        with tempfile.TemporaryDirectory() as folder,patch.object(manager,'STATE',Path(folder)):
            manager.prepare_director_login(state,engine)
            installed=engine.upload_component_files.call_args.args[3]
            path=next((Path(folder)/'director-auth').glob('*.secret'))
            original=path.read_text()
            self.assertEqual(len(base64.b64decode(original,validate=True)),64)
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(installed['dst-director-login.secret'],{'data':original,'mode':0o400})
            self.assertIn('export SERVER_LOGIN_PASSWORD_SECRET',installed['dst-component.sh']['data'])
            self.assertNotIn(original,installed['dst-component.sh']['data'])
            state['services']['director']['id']='replacement'
            manager.prepare_director_login(state,engine)
            engine.upload_component_files.assert_called_with('replacement',state['id'],'director',installed)
            state['worldId']='sh-test-second'
            manager.prepare_director_login(state,engine)
            self.assertNotEqual(engine.upload_component_files.call_args.args[3]['dst-director-login.secret']['data'],original)
        engine.create_component.assert_not_called()
        engine.lifecycle.assert_not_called()

    def test_login_secret_migration_leaves_a_running_director_alone(self):
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.return_value={'State':{'Status':'running'}}
        state={'id':'a'*32,'worldId':'sh-test-first','services':{'director':{'id':'running'}}}
        with tempfile.TemporaryDirectory() as folder,patch.object(manager,'STATE',Path(folder)):
            manager.prepare_director_login(state,engine)
            self.assertEqual(list(Path(folder).iterdir()),[])
        engine.upload_component_files.assert_not_called()

    def test_gateway_publication_flag_is_only_accepted_as_a_boolean_for_start(self):
        for action,value in [('services.start','false'),('services.stop',False)]:
            state={'id':'a'*32}
            with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save') as save:
                with self.assertRaisesRegex(ValueError,'typed start'):manager.dispatch({'action':action,'publishGateway':value},FakeEngine())
                save.assert_not_called();self.assertNotIn('operation',state)

    def test_backup_completion_can_be_observed_without_releasing_the_owning_update_operation(self):
        state={'id':'a'*32,'operation':{'id':'update','phase':'running'},'backups':{'backup':{'phase':'running','job':'owned','name':'backup-fixture.dump'}}}
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.return_value={'State':{'Status':'exited','ExitCode':0}}
        engine.backup_report.return_value={'ok':True,'name':'backup-fixture.dump','mode':'create','sha256':'b'*64,'bytes':100}
        with patch.object(manager,'save'):manager.observe_backup_jobs(state,engine)
        self.assertEqual(state['backups']['backup']['phase'],'completed')
        self.assertEqual(state['operation'],{'id':'update','phase':'running'})

    def test_map_memory_increase_is_applied_and_persisted_for_future_preparation(self):
        state={'id':'a'*32,'worldPlan':{'maps':[{'map':'Survival_1','partitions':[1],'memoryBytes':12*1024**3,'initialReplicas':1}]},'services':{'game-1':{'id':'owned'}}}
        engine=Mock(spec=manager.Engine);engine.assert_owned.return_value={'State':{'Status':'running'},'HostConfig':{'Memory':12*1024**3}}
        with patch.object(manager,'save'),patch.object(manager.Path,'read_text',return_value='MemTotal: 41943040 kB\nMemAvailable: 20971520 kB\n'):
            result=manager.set_map_memory(state,engine,'Survival_1',16)
        self.assertEqual(result['memoryGiB'],16);self.assertFalse(result['restartRequired'])
        self.assertEqual(state['mapMemoryOverrides']['Survival_1'],16*1024**3)
        self.assertEqual(state['worldPlan']['initialMemoryBytes'],16*1024**3)
        self.assertNotIn('pendingMemoryChange',state)
        engine.set_component_memory.assert_called_once_with('owned','a'*32,'game-1',16*1024**3)
        engine.lifecycle.assert_not_called()

    def test_live_memory_decrease_applies_and_failed_increase_keeps_recoverable_intent(self):
        state={'id':'a'*32,'worldPlan':{'maps':[{'map':'Survival_1','partitions':[1],'memoryBytes':12*1024**3,'initialReplicas':1}]},'services':{'game-1':{'id':'owned'}}}
        engine=Mock(spec=manager.Engine);engine.assert_owned.return_value={'State':{'Status':'running'},'HostConfig':{'Memory':12*1024**3}}
        with patch.object(manager,'save'),patch.object(manager.Path,'read_text',return_value='MemTotal: 41943040 kB\nMemAvailable: 20971520 kB\n'):
            result=manager.set_map_memory(state,engine,'Survival_1',8)
            self.assertFalse(result['restartRequired'])
            self.assertEqual(state['mapMemoryOverrides']['Survival_1'],8*1024**3)
            engine.set_component_memory.assert_called_once_with('owned','a'*32,'game-1',8*1024**3)
            engine.lifecycle.assert_not_called()
            engine.set_component_memory.side_effect=manager.EngineError('Interrupted update')
            with self.assertRaises(manager.EngineError):manager.set_map_memory(state,engine,'Survival_1',16)
        self.assertEqual(state['pendingMemoryChange'],{'map':'Survival_1','bytes':16*1024**3})
        self.assertEqual(state['mapMemoryOverrides']['Survival_1'],8*1024**3)

    def test_live_memory_reduction_remains_available_when_host_headroom_is_low(self):
        state={'id':'a'*32,'worldPlan':{'maps':[{'map':'Survival_1','partitions':[1],'memoryBytes':12*1024**3,'initialReplicas':1}]},'services':{'game-1':{'id':'owned'}}}
        engine=Mock(spec=manager.Engine);engine.assert_owned.return_value={'State':{'Status':'running'},'HostConfig':{'Memory':12*1024**3}}
        with patch.object(manager,'save'),patch.object(manager.Path,'read_text',return_value='MemTotal: 41943040 kB\nMemAvailable: 1048576 kB\n'):
            result=manager.set_map_memory(state,engine,'Survival_1',8)
        self.assertFalse(result['restartRequired'])
        engine.set_component_memory.assert_called_once_with('owned','a'*32,'game-1',8*1024**3)
        engine.lifecycle.assert_not_called()

    def test_memory_choice_is_persisted_without_starting_or_stopping_any_container(self):
        state={'id':'a'*32};engine=Mock()
        template={'world':{'spec':{'utilities':{'director':{'spec':{'configFiles':{'files':{'director.ini':'[ DeepDesert_1 ]\nMinServers=0\n[ Story ]\nEnableAutomaticInstanceScaling=true\n'}}}}}}}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'read_template',return_value=template),patch.object(manager,'save') as save:
            self.assertTrue(manager.dispatch({'action':'memory.policy'},engine)['enabled'])
            result=manager.dispatch({'action':'memory.policy.set','enabled':False},engine)
            self.assertFalse(result['enabled']);self.assertEqual(state['classicAutomaticMaps'],['Story'])
            save.assert_called_once_with(state)
            self.assertFalse(manager.dispatch({'action':'memory.policy'},engine)['enabled'])
            for choice in ('cascading', 'parallel'):
                result = manager.dispatch({'action':'memory.policy.set','startup':choice},engine)
                self.assertEqual(result, {'enabled':False,'startup':choice})
                self.assertEqual(manager.dispatch({'action':'memory.policy'},engine),result)
            self.assertEqual(manager.dispatch({'action':'memory.policy.set','enabled':True},engine),
                             {'enabled':True,'startup':'parallel'})
            for bad in (None, 'off', True):
                with self.assertRaises(ValueError):
                    manager.dispatch({'action':'memory.policy.set','startup':bad},engine)
            with self.assertRaises(ValueError):manager.dispatch({'action':'memory.policy.set','enabled':'false'},engine)
        engine.lifecycle.assert_not_called()

    def test_classic_memory_mode_retains_an_ordinary_started_map_without_dispatching_a_stop(self):
        state={'id':'a'*32,'worldId':'sh-fixture','desiredState':'running','memoryBalancingEnabled':False,
               'scaler':{'coreAdapterApplied':True},'mapTargets':{'game-3':'running'},
               'worldPlan':{'maps':[{'map':'SH_Arrakeen','partitions':[3],'initialReplicas':0}]}}
        patch_value=[{'op':'replace','path':'/spec/replicas','value':0},{'op':'replace','path':'/spec/partitions','value':[]}]
        with patch('manager.threading.Thread') as thread:
            result=manager.request_scale(state,FakeEngine(),'sh-fixture-sh-arrakeen',patch_value)
        self.assertEqual(result['spec']['partitions'],[3]);thread.assert_not_called()

    def test_classic_memory_mode_honors_explicit_warm_off_and_stock_automatic_maps(self):
        for extra in ({'manualPins':{'game-3':False}},{'classicAutomaticMaps':['SH_Arrakeen']}):
            state={'id':'a'*32,'worldId':'sh-fixture','desiredState':'running','memoryBalancingEnabled':False,
                   'scaler':{'coreAdapterApplied':True},'mapTargets':{'game-3':'running'},
                   'worldPlan':{'maps':[{'map':'SH_Arrakeen','partitions':[3],'initialReplicas':0}]},**extra}
            patch_value=[{'op':'replace','path':'/spec/replicas','value':0},{'op':'replace','path':'/spec/partitions','value':[]}]
            with patch.object(manager,'public_state',return_value={'services':[{'component':'game-3','state':'running','players':0}]}),patch.object(manager,'save'),patch('manager.threading.Thread') as thread:
                result=manager.request_scale(state,FakeEngine(),'sh-fixture-sh-arrakeen',patch_value)
            self.assertEqual(result['spec']['partitions'],[]);thread.return_value.start.assert_called_once()

    def test_version_read_is_allowed_during_operations_and_never_saves_state(self):
        with patch.object(manager,'project_state',return_value={'operation':{'phase':'running'}}),patch.object(manager,'installed_version',return_value={'appId':'4754530','installedBuild':'120'}),patch.object(manager,'save') as save:
            self.assertEqual(manager.dispatch({'action':'assets.version'},FakeEngine())['installedBuild'],'120')
            save.assert_not_called()

    def test_scheduled_restart_identity_is_persisted_before_background_dispatch(self):
        state={'id':'a'*32}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save') as save,\
             patch.object(manager,'public_state',side_effect=lambda value,engine:value),patch('manager.threading.Thread') as thread:
            reply=manager.dispatch({'action':'services.restart','requestId':'b'*32},FakeEngine())
            self.assertEqual(reply['operation']['requestId'],'b'*32)
            save.assert_called_once_with(state);thread.return_value.start.assert_called_once()
        for action,request_id in [('services.restart','invalid'),('services.stop','b'*32),('services.restart',[] )]:
            state={'id':'a'*32}
            with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save') as save:
                with self.assertRaisesRegex(ValueError,'request identity'):manager.dispatch({'action':action,'requestId':request_id},FakeEngine())
                save.assert_not_called();self.assertNotIn('operation',state)
        state={'id':'a'*32,'backups':{'fixture':{'phase':'running'}}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save') as save:
            with self.assertRaises(manager.OperationBusyError):manager.dispatch({'action':'services.restart','requestId':'b'*32},FakeEngine())
            save.assert_not_called();self.assertNotIn('operation',state)

    def test_scheduled_update_build_and_request_are_persisted_before_background_dispatch(self):
        state={'id':'a'*32}
        request={'action':'updates.apply','requestId':'b'*32,'expectedBuild':'121','allowOnline':True}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save') as save,\
             patch.object(manager,'public_state',side_effect=lambda value,engine:value),patch('manager.threading.Thread') as thread:
            reply=manager.dispatch(request,FakeEngine())
            self.assertEqual(reply['operation']['requestId'],'b'*32)
            self.assertEqual(reply['operation']['expectedBuild'],'121')
            save.assert_called_once_with(state);thread.return_value.start.assert_called_once()

    def test_party_sharing_persists_only_its_ini_setting_without_restarting_services(self):
        state={'id':'a'*32,'services':{'director':{'id':'own-director'}},'scaler':{'id':'own-scaler'}}
        engine=FakeEngine();engine.upload_component_files=Mock();engine.lifecycle=Mock()
        source='[ CB_Story_DestroyedZanovar ]\nMinServers=0\nNumExtraServers=0\n'
        with patch.object(manager,'map_policy',return_value={'ini':source}):
            result=manager.set_party_sharing(state,engine,'CB_Story_DestroyedZanovar',False)
        self.assertFalse(result['sharedParties'])
        self.assertEqual(state['directorIni'],'[ CB_Story_DestroyedZanovar ]\nMaxParties=1\nMinServers=0\nNumExtraServers=0\n')
        self.assertEqual(result['applyDelaySeconds'],60)
        engine.lifecycle.assert_not_called()
        with self.assertRaises(ValueError):manager.set_party_sharing(state,engine,'other',True)
    def test_map_restart_preserves_policy_and_reuses_native_admission(self):
        state={'id':'a'*32,'desiredState':'running','services':{'game-1':{'id':'own-game'}},
               'worldPlan':{'games':[{'partition':1}]},
               'manualPins':{'game-1':False},'mapTargets':{'game-1':'running'}}
        engine=FakeEngine();engine.lifecycle=Mock()
        with patch.object(manager,'control_map') as control:
            result=manager.restart_map(state,engine,1,True)
            control.assert_called_once_with(state,engine,1,True,force=True,automatic=True)
        self.assertEqual(result,{'noop':False,'restarted':1})
        self.assertEqual(state['manualPins'],{'game-1':False})
        self.assertEqual(state['mapTargets'],{'game-1':'running'})
        engine.lifecycle.assert_called_once_with('own-game','a'*32,'stop')

    def test_map_restart_never_starts_a_cold_map_or_an_unlisted_partition(self):
        state={'id':'a'*32,'desiredState':'running','services':{},'worldPlan':{'games':[{'partition':8}]}}
        with patch.object(manager,'control_map') as control:
            self.assertEqual(manager.restart_map(state,FakeEngine(),8),{'noop':True,'restarted':0})
            with self.assertRaises(ValueError):manager.restart_map(state,FakeEngine(),2)
            control.assert_not_called()

    def test_map_restart_retains_an_implicit_core_map_target(self):
        state={'id':'a'*32,'desiredState':'running','services':{'game-1':{'id':'own-game'}},'mapTargets':{}}
        state['worldPlan']={'games':[{'partition':1}]}
        engine=FakeEngine();engine.lifecycle=Mock()
        def start(*args,**kwargs):state['mapTargets']['game-1']='running'
        with patch.object(manager,'control_map',side_effect=start):manager.restart_map(state,engine,1,True)
        self.assertEqual(state['mapTargets'],{})

    def test_map_restart_requires_confirmation_for_occupied_or_unknown_maps(self):
        state={'id':'a'*32,'desiredState':'running','services':{'game-1':{'id':'own-game'}}}
        state['worldPlan']={'games':[{'partition':1}]}
        engine=FakeEngine();engine.lifecycle=Mock()
        for count in [None,2]:
            with patch.object(manager,'public_state',return_value={'services':[{'component':'game-1','players':count}]}):
                with self.assertRaisesRegex(ValueError,'Confirm the restart'):manager.restart_map(state,engine,1)
        engine.lifecycle.assert_not_called()

    def test_scaler_identity_cannot_use_database_credentials_or_general_management_actions(self):
        for action in ['scale.get','scale.patch']:manager.authorize_peer(10002,action)
        for action in ['status','credentials.save','database.create','backups.restore','rmq.publish','services.stop']:
            with self.assertRaises(ValueError):manager.authorize_peer(10002,action)
        with self.assertRaises(ValueError):manager.authorize_peer(12345,'scale.get')
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.state_patch=patch.object(manager,'STATE',self.root)
        self.state_patch.start()
    def tearDown(self): self.state_patch.stop();self.temp.cleanup()

    def test_project_identity_is_persisted_before_any_provisioning(self):
        first=manager.project_state(); second=manager.project_state()
        self.assertEqual(first['id'],second['id'])
        self.assertEqual(len(first['id']),32)

    def test_chat_off_can_delete_only_its_queue_during_another_operation(self):
        state=manager.project_state();state['operation']={'phase':'running'};manager.save(state)
        engine=FakeEngine()
        with patch.object(manager,'chat_queue',return_value={'messages':[],'skipped':False}) as chat:
            self.assertEqual(manager.dispatch({'action':'chat.queue.delete'},engine),{'messages':[],'skipped':False})
            chat.assert_called_once_with(state,engine,'delete')
            for action in ['chat.queue.declare','chat.queue.drain']:
                with self.assertRaises(manager.OperationBusyError):manager.dispatch({'action':action},engine)
            self.assertEqual(chat.call_count,1)

    def test_ambiguous_database_create_is_not_repeated(self):
        state=manager.project_state(); engine=FakeEngine()
        assets={'state':'downloaded','images':[{'archive':'prerequisites/igw-postgres.tar','tags':['registry.funcom.com/funcom/self-hosting/igw-postgres:test']}]}
        with patch.object(manager,'assets_state',return_value=assets):
            with self.assertRaises(RuntimeError): manager.provision_database(state,engine,18932)
            self.assertEqual(manager.project_state()['phase'],'database-create-needs-recovery')
            with self.assertRaises(ValueError): manager.provision_database(manager.project_state(),engine,18932)
        self.assertEqual(engine.creates,1)

    def test_initialize_waits_for_health_before_any_sql(self):
        state=manager.project_state(); state['database']={'id':'own','name':'own','port':18932};state['phase']='database-starting'
        engine=FakeEngine();engine.health='starting'
        with self.assertRaises(ValueError): manager.initialize_database(state,engine)
        self.assertEqual(engine.execs,[])

    def test_status_never_returns_secrets_or_private_state(self):
        state=manager.project_state();state['privatePassword']='secret-value'
        (self.root/'postgres-admin.password').write_text('secret-value')
        with patch.object(manager,'assets_state',return_value={'state':'not-installed','images':[]}):
            public=manager.public_state(state,FakeEngine())
        self.assertNotIn('secret-value',json.dumps(public))
        self.assertNotIn('privatePassword',public)

    def test_public_database_scope_changes_with_owned_instance_and_backup_keeps_operation_binding(self):
        state=manager.project_state();state['database']={'id':'first-owned-pg','name':'owned-postgres','port':18932}
        state['backups']={'a'*32:{'name':'backup-1234-abcdef12.dump','phase':'completed','createdAt':1,'operationId':'b'*32}}
        with patch.object(manager,'assets_state',return_value={'state':'not-installed','images':[]}):
            first=manager.public_state(state,FakeEngine())
            state['database']['id']='second-owned-pg'
            second=manager.public_state(state,FakeEngine())
        self.assertNotEqual(first['database']['instanceId'],second['database']['instanceId'])
        self.assertNotIn('id',first['database'])
        self.assertEqual(first['backups'][0]['operationId'],'b'*32)

    def test_generic_container_commands_and_bad_credentials_are_rejected(self):
        with self.assertRaises(ValueError): manager.dispatch({'action':'container.stop','id':'existing-user-server'},FakeEngine())
        with self.assertRaises(ValueError): manager.dispatch({'action':'credentials.save','token':'x'*30+'\n'},FakeEngine())
        self.assertFalse((self.root/'funcom-token').exists())

    def test_long_operation_keeps_status_available_and_rejects_duplicate_dispatch(self):
        entered=threading.Event();release=threading.Event();calls=[]
        def slow_operation(state,engine):
            calls.append(state['id']);entered.set();release.wait(timeout=5)
        try:
            with patch.object(manager,'prepare_connections',side_effect=slow_operation):
                reply=manager.dispatch({'action':'connections.prepare'},FakeEngine())
                self.assertEqual(reply['operation']['phase'],'running')
                self.assertTrue(entered.wait(timeout=2))
                status=manager.dispatch({'action':'status'},FakeEngine())
                self.assertEqual(status['operation']['id'],reply['operation']['id'])
                with self.assertRaises(ValueError):manager.dispatch({'action':'connections.prepare'},FakeEngine())
                self.assertEqual(len(calls),1)
                release.set()
                deadline=time.monotonic()+5
                while manager.project_state()['operation']['phase']=='running' and time.monotonic()<deadline:time.sleep(.01)
                self.assertEqual(manager.project_state()['operation']['phase'],'completed')
        finally:release.set()

    def test_killed_backup_job_remains_visible_without_breaking_status_or_leaking_ids(self):
        class KilledBackup(FakeEngine):
            def assert_owned(self,*args):return {'State':{'Status':'exited','ExitCode':137}}
            def backup_report(self,*args):raise manager.EngineError('missing report')
        state=manager.project_state()
        state['backups']={'a'*32:{'name':'backup-12345678-abcdef12.dump','phase':'running','job':'private-job-identity','createdAt':1}}
        manager.save(state)
        result=manager.public_state(state,KilledBackup())
        self.assertEqual(result['backups'][0]['phase'],'failed')
        self.assertNotIn('private-job-identity',json.dumps(result))
        self.assertIn('preserved',result['backups'][0]['error'])

    def test_restore_recovery_blocks_unrelated_mutations(self):
        state=manager.project_state();state['restore']={'phase':'recovery-required'};manager.save(state)
        with self.assertRaisesRegex(ValueError,'interrupted database restore'):
            manager.dispatch({'action':'services.start'},FakeEngine())

    def test_restart_finishes_the_existing_restore_instead_of_creating_another(self):
        state=manager.project_state()
        state['restore']={'id':'a'*32,'name':'backup-1234-abcdef12.dump','job':'existing','resume':True,'startedAt':1}
        state['operation']={'phase':'running'}
        class FinishedRestore(FakeEngine):
            def assert_owned(self,*args):return {'State':{'Status':'exited','ExitCode':0}}
            def backup_report(self,*args):return {'operationId':'a'*32,'target':'dune','name':'backup-1234-abcdef12.dump','phase':'completed','ok':True}
        with patch.object(manager,'CONFIG',self.root/'config'),patch.object(manager,'start_services') as start,patch.object(manager,'public_state',return_value={}):
            manager.resume_interrupted_restore(state,FinishedRestore())
            start.assert_called_once()
            self.assertEqual(state['operation']['phase'],'completed')
            self.assertEqual(state['restore']['phase'],'completed')
            self.assertFalse(json.loads((self.root/'config/docker-maintenance.json').read_text())['active'])

    def test_map_admission_rejects_memory_pressure_before_creating_a_container(self):
        state=manager.project_state();state.update(desiredState='running',services={},worldPlan={
            'games':[{'partition':8,'map':'DeepDesert_1'}],'maps':[{'map':'DeepDesert_1','memoryBytes':15*1024**3}]})
        engine=FakeEngine();engine.create_component=Mock()
        with patch.object(manager.resource_policy,'host_capacity',return_value={'availableBytes':1024*1024}):
            with self.assertRaisesRegex(ValueError,'This start needs'):manager.control_map(state,engine,8,True)
    def test_deep_desert_admits_configured_swap_without_using_physical_reserve(self):
        gib = manager.resource_policy.GIB
        state = {'memorySwap': {'enabled': True, 'perServerGiB': 2}}
        capacity = {'availableBytes': int(15.8*gib), 'swapFreeBytes': int(3.4*gib)}
        self.assertTrue(manager.map_start_fits(state, 15*gib, capacity))
        self.assertFalse(manager.map_start_fits({}, 15*gib, capacity))
        self.assertFalse(manager.map_start_fits(state, 15*gib, {**capacity, 'swapFreeBytes': gib}))
        self.assertFalse(manager.map_start_fits(state, gib, {'availableBytes': gib, 'swapFreeBytes': 8*gib}))

    def test_map_start_does_not_reserve_unused_memory_in_other_maps_limits(self):
        gib=1024**3
        state={'id':'a'*32,'desiredState':'running','services':{f'game-{n}':{'id':str(n),'phase':'prepared'} for n in (1,2,8)},
               'worldPlan':{'games':[{'map':'DeepDesert_1','partition':8}],
                            'maps':[{'map':'DeepDesert_1','partitions':[8],'memoryBytes':13*gib,'initialReplicas':0}]}}
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.side_effect=lambda identifier,*args:{'State':{'Status':'created' if identifier=='8' else 'running'},'HostConfig':{'Memory':(14 if identifier=='1' else 2)*gib}}
        with patch.object(manager.resource_policy,'host_capacity',return_value={'availableBytes':16*gib}),patch.object(manager,'save'),patch.object(manager,'set_map_floor'),patch.object(manager,'prepare_map_observers'),patch.object(manager,'public_state',return_value={}),patch.object(manager.regis_compatibility,'assert_prepared_images'):
            manager.control_map(state,engine,8,True)
        engine.lifecycle.assert_called_once_with('8','a'*32,'start')
        engine.create_component.assert_not_called()

    def test_unknown_map_occupancy_requires_an_explicit_confirmed_stop(self):
        state=manager.project_state();state.update(desiredState='running',services={'game-8':{'id':'own-map','phase':'prepared'}},
            worldPlan={'games':[{'partition':8,'map':'DeepDesert_1'}],'maps':[{'map':'DeepDesert_1','initialReplicas':0}]})
        engine=FakeEngine();engine.lifecycle=Mock()
        with patch.object(manager,'public_state',return_value={'services':[{'component':'game-8','players':None}]}),patch.object(manager,'set_map_floor') as floor:
            with self.assertRaisesRegex(ValueError,'occupancy is unknown'):manager.control_map(state,engine,8,False)
            engine.lifecycle.assert_not_called()
            floor.assert_not_called()
            manager.control_map(state,engine,8,False,force=True)
            floor.assert_called_once_with(state,engine,'DeepDesert_1',False)
        engine.lifecycle.assert_called_once_with('own-map',state['id'],'stop')
        self.assertEqual(state['mapTargets']['game-8'],'stopped')

    def test_director_scaling_is_journaled_and_keeps_other_mutations_serial(self):
        state=manager.project_state();state.update(worldId='sh-fixture',desiredState='running',scaler={'coreAdapterApplied':True},
            services={},worldPlan={'maps':[{'map':'SH_Arrakeen','partitions':[3],'initialReplicas':0,'memoryBytes':2*1024**3}]})
        entered=threading.Event();release=threading.Event()
        def slow_map(*args,**kwargs):entered.set();release.wait(5)
        patch_value=[{'op':'replace','path':'/spec/replicas','value':1},{'op':'replace','path':'/spec/partitions','value':[3]}]
        try:
            with patch.object(manager,'public_state',return_value={'services':[]}),patch.object(manager,'control_map',side_effect=slow_map) as control:
                reply=manager.request_scale(state,FakeEngine(),'sh-fixture-sh-arrakeen',patch_value)
                self.assertEqual(reply['spec']['partitions'],[3]);self.assertTrue(entered.wait(2))
                with self.assertRaisesRegex(ValueError,'in progress'):manager.dispatch({'action':'services.stop'},FakeEngine())
                release.set();deadline=time.monotonic()+5
                while manager.project_state()['operation']['phase']=='running' and time.monotonic()<deadline:time.sleep(.01)
                self.assertEqual(manager.project_state()['operation']['phase'],'completed')
                self.assertEqual(control.call_args.args[2:],(3,True));self.assertTrue(control.call_args.kwargs['automatic'])
        finally:release.set()

    def test_director_does_not_accept_an_allocation_that_cannot_start(self):
        gib = manager.resource_policy.GIB
        state = manager.project_state()
        state.update(worldId='sh-fixture', desiredState='running', scaler={'coreAdapterApplied': True},
            services={}, memorySwap={'enabled': True, 'perServerGiB': 2},
            worldPlan={'maps':[{'map':'DeepDesert_1','partitions':[8],'initialReplicas':0,'memoryBytes':15*gib}]})
        desired = [{'op':'replace','path':'/spec/replicas','value':1},
                   {'op':'replace','path':'/spec/partitions','value':[8]}]
        engine = FakeEngine()
        with patch.object(manager.resource_policy, 'host_capacity',
                          return_value={'availableBytes':15*gib, 'swapFreeBytes':gib}), \
             patch.object(manager.threading, 'Thread') as thread:
            with self.assertRaisesRegex(ValueError, 'physical host headroom'):
                manager.request_scale(state, engine, 'sh-fixture-deepdesert-1', desired)
        self.assertNotIn('scalePending', state)
        self.assertNotIn('mapTargets', state)
        thread.assert_not_called()

    def test_director_cannot_retire_a_pinned_or_unobserved_occupied_map(self):
        state=manager.project_state();state.update(worldId='sh-fixture',desiredState='running',scaler={'coreAdapterApplied':True},
            services={},memoryBalancingEnabled=True,mapTargets={'game-3':'running'},worldPlan={'maps':[{'map':'SH_Arrakeen','partitions':[3],'initialReplicas':0}]})
        value=[{'op':'replace','path':'/spec/replicas','value':0},{'op':'replace','path':'/spec/partitions','value':[]}]
        with patch.object(manager,'public_state',return_value={'services':[{'component':'game-3','state':'running','players':None}]}):
            with self.assertRaisesRegex(ValueError,'occupancy is unknown'):manager.request_scale(state,FakeEngine(),'sh-fixture-sh-arrakeen',value)
        state['manualPins']={'game-3':True}
        with self.assertRaisesRegex(ValueError,'warm floor'):manager.request_scale(state,FakeEngine(),'sh-fixture-sh-arrakeen',value)
        self.assertEqual(state['mapTargets']['game-3'],'running')

    def test_interrupted_scale_reconciles_observed_containers_without_replaying(self):
        state=manager.project_state();state.update(services={'game-3':{'id':'own'}},
            mapTargets={'game-3':'stopped','game-4':'running'},
            scalePending={'phase':'running','availablePartitions':[3,4]})
        engine=FakeEngine()
        manager.recover_interrupted_scale(state,engine)
        self.assertEqual(state['mapTargets'],{'game-3':'running','game-4':'stopped'})
        self.assertEqual(state['scalePending']['phase'],'interrupted')
        self.assertEqual(engine.execs,[])

    def test_explicit_hagga_stop_and_start_update_the_live_director_floor(self):
        state=manager.project_state();state.update(desiredState='running',worldId='sh-fixture',
            scaler={'id':'scaler','phase':'prepared'},
            services={'director':{'id':'director'},'game-1':{'id':'hagga','phase':'prepared'}},
            worldPlan={'games':[{'partition':1,'map':'Survival_1'}],
                       'maps':[{'map':'Survival_1','partitions':[1],'initialReplicas':1}]})
        engine=Mock(spec=manager.Engine);engine.assert_owned.return_value={'State':{'Status':'running'}}
        engine.read_director_config.return_value=b'[ Survival_1 ]\nMaxParties=12\nMinServers=1\n'
        with patch.object(manager,'public_state',return_value={'services':[{'component':'game-1','players':0}]}):
            manager.control_map(state,engine,1,False)
            engine.set_director_floor.assert_called_once_with('scaler','director',state['id'],'Survival_1',0)
            ini=next(iter(engine.upload_component_files.call_args.args[3].values()))['data']
            self.assertIn('MinServers=0',ini);self.assertIn('MaxParties=12',ini)
            self.assertFalse(state['manualPins']['game-1']);self.assertEqual(state['mapTargets']['game-1'],'stopped')
            engine.set_director_floor.reset_mock()
            manager.control_map(state,engine,1,True)
            engine.set_director_floor.assert_called_once_with('scaler','director',state['id'],'Survival_1',1)
            self.assertTrue(state['manualPins']['game-1'])
        # The optional-map Warm API still cannot edit a required initial map.
        with self.assertRaisesRegex(ValueError,'configurable warm floor'):
            manager.set_map_floor(state,engine,'Survival_1',False)

    def test_map_floor_updates_only_installed_optional_map_and_keeps_custom_ini(self):
        state=manager.project_state();state.update(services={'director':{'id':'director'}},worldId='sh-fixture',
            worldPlan={'maps':[{'map':'SH_Arrakeen','partitions':[3],'initialReplicas':0}]})
        engine=Mock();engine.read_director_config.return_value=b'[ SH_Arrakeen ]\nMaxParties=1\nMinServers=0\n'
        result=manager.set_map_floor(state,engine,'SH_Arrakeen',True)
        self.assertEqual(result['minServers'],1)
        uploaded=engine.upload_component_files.call_args.args[3]
        ini=next(iter(uploaded.values()))['data']
        self.assertIn('MaxParties=1',ini);self.assertIn('MinServers=1',ini)
        self.assertTrue(manager.project_state()['manualPins']['game-3'])
        for name,value in [('foreign',True),('SH_Arrakeen','true')]:
            with self.assertRaises(ValueError):manager.set_map_floor(state,engine,name,value)
        self.assertEqual(engine.upload_component_files.call_count,1)


if __name__=='__main__':unittest.main()
