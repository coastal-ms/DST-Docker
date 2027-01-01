from pathlib import Path
import os
import re
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from settings_service import SavedSettings, SettingsConflict, WORLD_SECTION, assignments
import manager


class MapSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.saved=Path(self.temp.name)
        (self.saved/'UserSettings').mkdir()
        self.global_file=self.saved/'UserSettings/UserServerCustomSettings.ini'
        self.global_file.write_text('; keep comment\n[Rules]\nMultiplier=1\n+Array=keep\n')
        self.store=SavedSettings(self.saved)

    def tearDown(self):self.temp.cleanup()

    def write(self,target,raw=None,inherit=False,revision=None):
        return self.store.dispatch({'action':'maps.write','target':target,'file':'server','raw':raw,
            'inherit':inherit,'revision':revision or self.store.map_read(target,'server')['revision']})

    def test_parent_and_local_values_share_a_revision(self):
        self.global_file.write_text(WORLD_SECTION+'\nWaterExtractionSpeed=7\n')
        local=self.write('8',WORLD_SECTION+'\nWaterExtractionSpeed=5\n')
        self.assertIn('WaterExtractionSpeed=7',local['globalRaw'])
        self.assertIn('WaterExtractionSpeed=5',local['raw'])
        self.assertEqual(self.store.map_read('1','server')['raw'],local['globalRaw'])
        self.global_file.write_text(WORLD_SECTION+'\nWaterExtractionSpeed=9\n')
        with self.assertRaises(SettingsConflict):
            self.write('8',inherit=True,revision=local['revision'])

    def test_each_catalog_key_is_the_only_override_when_edited_alone(self):
        # Distinct sentinel values exercise INI routing independently of game validation.
        catalog = Path(__file__).resolve().parents[2]/'webui/src/pages/gameconfig/inGameRules.ts'
        rules = catalog.read_text(encoding='utf8').split('export const menu')[0]
        keys = re.findall(r"(\w+): '", rules)
        self.assertEqual(len(set(keys)), 49)
        global_rules = WORLD_SECTION + '\n' + ''.join(f'{key}=1\n' for key in keys)
        self.global_file.write_text(global_rules)
        for i, key in enumerate(keys):
            with self.subTest(key=key):
                target = ('1', '8', '38')[i % 3]
                changed = global_rules.replace(f'\n{key}=1\n', f'\n{key}=2\n')
                self.assertEqual(self.write(target, changed)['overrideKeys'], [key.lower()])
                for new in (changed, global_rules.replace('=1', '=3')):
                    self.store.write('server',new,self.store.read('server')['revision'],True)
                    self.store = SavedSettings(self.saved)
                    self.store.migrate_maps(new)
                    result = self.store.map_read(target, 'server')
                    self.assertEqual(result['overrideKeys'], [key.lower()])
                    expected = assignments(new)
                    expected[key.lower()] = f'{key}=2\n'
                    self.assertEqual(assignments(result['raw']), expected)
                self.write(target, inherit=True)
                self.store.write('server',global_rules,self.store.read('server')['revision'],True)

    def test_partition_save_never_changes_global_or_another_partition(self):
        original=self.global_file.read_bytes()
        first=self.write('1','[Rules]\nMultiplier=3\n')
        self.assertTrue(first['overridden'])
        self.assertEqual(self.store.map_read('8','server')['raw'],original.decode())
        self.assertEqual(self.global_file.read_bytes(),original)
        self.write('8','[Rules]\nMultiplier=5\n')
        self.assertEqual(self.store.map_read('1','server')['raw'],'[Rules]\nMultiplier=3\n')

    def test_security_zones_override_inherits_without_replacing_global_game_ini(self):
        game_ini = self.saved/'UserSettings/UserGame.ini'
        stock = '[/Script/DuneSandbox.SecurityZonesSubsystem]\nm_bAreSecurityZonesEnabled=True\n[Other]\nKeep=Yes\n'
        game_ini.write_text(stock)
        before = self.store.map_read('101', 'game')
        saved = self.store.map_write({'target':'101','file':'game','revision':before['revision'],
                                      'raw':before['raw'].replace('=True','=False')})
        self.assertIn('m_bAreSecurityZonesEnabled=False', saved['raw'])
        self.assertIn('m_bAreSecurityZonesEnabled=True', self.store.map_read('8','game')['raw'])
        self.assertEqual(game_ini.read_text(),stock)
        restored = self.store.map_write({'target':'101','file':'game','revision':saved['revision'],'inherit':True})
        self.assertFalse(restored['overridden'])
        self.assertIn('m_bAreSecurityZonesEnabled=True', restored['raw'])

    def test_global_defaults_flow_to_both_supported_maps_without_replacing_an_own_copy(self):
        current=self.store.read('server')
        self.store.write('server','[Rules]\nMultiplier=2\n',current['revision'],current['fileExists'])
        for target in ('1','8'):
            self.assertFalse(self.store.map_read(target,'server')['overridden'])
            self.assertEqual(self.store.map_read(target,'server')['raw'],'[Rules]\nMultiplier=2\n')
        self.write('1','[Rules]\nMultiplier=5\n')
        current=self.store.read('server')
        self.store.write('server','[Rules]\nMultiplier=3\n',current['revision'],current['fileExists'])
        self.assertEqual(self.store.map_read('1','server')['raw'],'[Rules]\nMultiplier=5\n')
        self.assertEqual(self.store.map_read('8','server')['raw'],'[Rules]\nMultiplier=3\n')

    def test_inherited_draft_conflicts_with_global_edit_and_identical_override_creation(self):
        before=self.store.map_read('1','server')
        self.global_file.write_text('[Rules]\nMultiplier=2\n')
        with self.assertRaises(SettingsConflict):self.write('1','stale',revision=before['revision'])
        before=self.store.map_read('1','server')
        self.write('1',before['raw'])
        with self.assertRaises(SettingsConflict):self.write('1','stale',revision=before['revision'])

    def test_override_is_independent_and_reset_backs_up_then_resumes_global(self):
        self.write('1','[Rules]\nMultiplier=3\n')
        before=self.store.map_read('1','server')
        self.global_file.write_text('[Rules]\nMultiplier=9\n')
        self.assertNotEqual(self.store.map_read('1','server')['revision'],before['revision'])
        result=self.write('1',inherit=True)
        self.assertFalse(result['overridden'])
        self.assertEqual(result['raw'],self.global_file.read_text())
        backup=self.saved/'UserSettings/.dst-map-settings/1/UserSettings/.dst-backups'/result['backup']
        self.assertEqual(backup.read_text(),'[Rules]\nMultiplier=3\n')

    def test_invalid_targets_and_symlinked_directories_are_rejected(self):
        for target in ['../1','0','01',1,None,'9999999']:
            with self.assertRaises(ValueError):self.store.map_read(target,'server')
        root=self.saved/'UserSettings/.dst-map-settings'
        root.symlink_to(self.saved,target_is_directory=True)
        with self.assertRaises(ValueError):self.store.map_read('1','server')

    def test_inherited_source_change_during_replacement_does_not_save_a_stale_copy(self):
        before=self.store.map_read('1','server')
        real=tempfile.mkstemp
        def change(*args,**kwargs):
            self.global_file.write_text('new manual settings')
            return real(*args,**kwargs)
        with patch('settings_service.tempfile.mkstemp',side_effect=change):
            with self.assertRaises(SettingsConflict):self.write('1','stale',revision=before['revision'])
        self.assertFalse(self.store.map_read('1','server')['overridden'])

    def test_backup_duration_follows_map_snapshot_and_preserves_manual_settings(self):
        source = Path(__file__).with_name('native-game.sh').read_text()
        fragment = source[source.index('custom="$effective/UserServerCustomSettings.ini"'):
                          source.index('if [ -L "$settings/.dst-startup-exec-commands" ]')]
        game = self.saved / 'UserGame.ini'
        engine = self.saved / 'UserEngine.ini'
        custom = self.saved / 'UserServerCustomSettings.ini'
        key = 'm_BaseBackupToolTimeRestrictionInSeconds='
        for hours, preset, explicit, override, expected in [
            ('0.02', 'Custom', '', '', '72'),
            ('0.01', 'Custom', '', '', '36'),
            ('0', 'Custom', '', '', '0'),
            ('16.000000', 'Custom', '', '', None),
            ('0.02', 'Custom', key+'10', '', '10'),
            ('0.02', 'Custom', '', 'dw.OverrideBaseBackupToolTimeRestrictionInSeconds=0', None),
            ('0.02', 'Easy', '', '', None),
            ('invalid', 'Custom', '', '', None),
        ]:
            with self.subTest(hours=hours, preset=preset, explicit=explicit, override=override):
                custom.write_text('[/Script/DuneSandbox.UserServerCustomSettings]\r\n'
                                  f'DifficultyLevel={preset}\r\nBaseBackupToolTimeRestriction={hours}\r\n')
                game.write_text('[/Script/DuneSandbox.BuildingSettings]\n; keep\n'+explicit)
                engine.write_text('[ConsoleVariables]\n'+override)
                subprocess.run(['sh', '-ec', fragment], check=True,
                               env={**os.environ, 'effective':str(self.saved), 'ini':str(game), 'family':'DeepDesert'})
                entries = [line for line in game.read_text().splitlines() if line.startswith(key)]
                self.assertEqual(entries, [] if expected is None else [key+expected])
                self.assertIn('; keep', game.read_text())

    def test_automatic_comparison_of_full_and_pending_copies_only(self):
        original = WORLD_SECTION + '\nbAllowSandworms=False\nBuildingCostMultiplier=0.5\nGatheringAmount=2\n'
        self.global_file.write_text(original)
        legacy = original.replace('Multiplier=0.5','Multiplier=0')
        for target, prefix in [('1',''),('8','; DST-MapOverrides-v1\n; DST-Review-v1=ballowsandworms,gatheringamount\n')]:
            store=self.store.map_store(target,True)
            store.path('server').write_text(prefix+legacy)
        stale=self.store.map_read('8','server')['revision']
        new=original.replace('False','True').replace('Amount=2','Amount=3')
        self.store.write('server',new,self.store.read('server')['revision'],True)
        with self.assertRaises(SettingsConflict):
            self.write('8',legacy,revision=stale)
        for target in ['1','8']:
            store=self.store.map_store(target)
            result=self.store.map_read(target,'server')
            self.assertEqual(result['overrideKeys'],['buildingcostmultiplier'])
            self.assertIn('BuildingCostMultiplier=0',result['raw'])
            self.assertIn('bAllowSandworms=True',result['raw'])
            self.assertIn('GatheringAmount=3',result['raw'])
            self.assertNotIn('DST-Review',store.read('server')['raw'])
            self.assertNotIn('GatheringAmount',store.read('server')['raw'])
            self.assertTrue(next(store.root().rglob('*.bak')).read_text().endswith(legacy))
        self.store.migrate_maps(new)
        self.assertEqual(len(list(self.saved.rglob('*.bak'))),3)

    def test_equivalent_values_inherit_and_last_override_is_removed(self):
        raw=WORLD_SECTION+'\nbAllowSandworms=False\nGatheringAmount=1.000000\n'
        self.global_file.write_text(raw)
        same=raw.replace('False','false').replace('1.000000','1.0')
        store=self.store.map_store('8',True)
        store.path('server').write_text(same)
        self.store.migrate_maps(raw)
        self.assertFalse(store.path('server').exists())
        self.assertEqual(next(store.root().rglob('*.bak')).read_text(),same)
        self.assertTrue(self.write('8',raw.replace('False','True'))['overridden'])
        self.assertTrue(self.write('8',same)['overridden'])
        self.assertFalse(self.write('8',same.replace('bAllowSandworms=false\n',''))['overridden'])
        self.assertFalse(store.path('server').exists())

    def test_sandworms_survive_global_round_trip_restart_and_unrelated_map_edit(self):
        raw=WORLD_SECTION+'\nbAllowSandworms=False\n'
        self.global_file.write_text(raw)
        enabled=raw.replace('False','True')
        self.write('1',enabled)
        path=self.store.map_store('1').path('server')
        original=path.read_bytes()
        self.store.write('server',enabled,self.store.read('server')['revision'],True)
        self.store=SavedSettings(self.saved)
        self.store.migrate_maps(enabled)
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(self.store.map_read('1','server')['overrideKeys'],['ballowsandworms'])
        self.assertEqual(self.store.map_read('8','server')['raw'],enabled)
        self.write('1',enabled+'BuildingCostMultiplier=0\n')
        self.store.write('server',raw,self.store.read('server')['revision'],True)
        hagga=self.store.map_read('1','server')
        self.assertIn('bAllowSandworms=True',hagga['raw'])
        self.assertEqual(self.store.map_read('8','server')['raw'],raw)
        cleared=self.write('1',hagga['raw'].replace('bAllowSandworms=True\n',''))
        self.assertEqual(cleared['overrideKeys'],['buildingcostmultiplier'])
        self.assertIn('bAllowSandworms=False',cleared['raw'])
        self.assertEqual(self.write('1',inherit=True)['raw'],raw)

    def test_existing_override_matching_global_at_upgrade_is_untouched(self):
        raw=WORLD_SECTION+'\nBaseBackupToolTimeRestriction=0.01\n'
        self.global_file.write_text(raw)
        path=self.store.map_store('38',True).path('server')
        original='; DST-MapOverrides-v1\n'+raw
        path.write_text(original)
        self.store.migrate_maps(raw)
        self.store.write('server',raw.replace('0.01','0.02'),self.store.read('server')['revision'],True)
        self.assertEqual(path.read_text(),original)
        self.assertEqual(self.store.map_read('38','server')['raw'],raw)
        self.assertFalse((path.parent/'.dst-backups').exists())

    def test_real_startup_projection_uses_each_partition_and_keeps_running_snapshot(self):
        # Execute the actual launcher through its projection boundary in an
        # isolated filesystem; never run a game, Docker, chown or system tools.
        source=(Path(__file__).parent/'native-game.sh').read_text()
        boundary=source.index('if [ -L "$settings/.dst-startup-exec-commands" ]')
        source=source[:boundary]+'\n'
        work=self.saved/'world';work.mkdir()
        shared=work/'UserSettings';shared.mkdir()
        (shared/'UserGame.ini').write_text('global-game')
        (shared/'UserEngine.ini').write_text('global-engine')
        header = '[/Script/DuneSandbox.UserServerCustomSettings]\nDifficultyLevel=Custom\n'
        global_rules = header + 'bAllowSandworms=True\nBaseBackupToolTimeRestriction=0.01\n'
        desert_rules = header + 'bAllowSandworms=False\nBaseBackupToolTimeRestriction=0.02\n'
        (shared/'UserServerCustomSettings.ini').write_text(global_rules)
        store=SavedSettings(work)
        before=store.map_read('8','server')
        store.map_write({'target':'8','file':'server','raw':desert_rules,'revision':before['revision']})
        config=self.saved/'config';config.parent.mkdir(exist_ok=True)
        script=self.saved/'project.sh'
        source=source.replace('/home/dune/server/DuneSandbox/Saved',str(work)).replace("config='/home/dune/.config/Epic/Unreal Engine/Engine/Config'",'config='+str(config)).replace("mkdir -p '/home/dune/.config/Epic/Unreal Engine/Engine'",'true')
        script.write_text(source)
        def launch(partition, map_name, rules, game, seconds):
            subprocess.run(['sh',str(script),map_name],env={**os.environ,'SERVER_INDEX':partition},check=True)
            actual=(work/'Config/LinuxServer/ServerCustomSettings.ini').read_text()
            self.assertEqual(assignments(actual), assignments(rules))
            self.assertCountEqual(actual.splitlines(), rules.splitlines())
            self.assertEqual((config/'UserGame.ini').read_text(),
                             game + f'\n[/Script/DuneSandbox.BuildingSettings]\nm_BaseBackupToolTimeRestrictionInSeconds={seconds}\n')
            self.assertEqual((shared/'UserGame.ini').read_text(),game)

        launch('8','DeepDesert_1',desert_rules,'global-game',72)
        for global_value in (desert_rules, global_rules):
            store.write('server',global_value,store.read('server')['revision'],True)
            store.migrate_maps(global_value)
            launch('8','DeepDesert_1',desert_rules,'global-game',72)
        snapshot = (config/'UserGame.ini').read_bytes()
        # A live snapshot cannot change when shared configuration is saved.
        (shared/'UserGame.ini').write_text('new-global-game')
        self.assertEqual((config/'UserGame.ini').read_bytes(),snapshot)
        global_rules += 'GatheringAmount=3\n'
        desert_rules += 'GatheringAmount=3\n'
        (shared/'UserServerCustomSettings.ini').write_text(global_rules)
        launch('1','Survival_1',global_rules,'new-global-game',36)
        launch('8','DeepDesert_1',desert_rules,'new-global-game',72)
        store.map_write({'target':'8','file':'server','inherit':True,'revision':store.map_read('8','server')['revision']})
        launch('8','DeepDesert_1',global_rules,'new-global-game',36)


class ManagerMapSettingsTests(unittest.TestCase):
    def test_map_local_engine_files_are_rejected_without_writes(self):
        state={'id':'a'*32,'worldPlan':{'games':[{'partition':1,'map':'Survival_1'}]}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'settings_request') as request:
            for action in ('map-settings.read','map-settings.write'):
                with self.assertRaisesRegex(ValueError,'Custom Server Settings and Security Zones'):
                    manager.dispatch({'action':action,'target':'1','file':'engine'},Mock())
            request.assert_not_called()

    def test_gameplay_scopes_reject_overmap_and_story_maps(self):
        state={'id':'a'*32,'worldPlan':{'games':[{'partition':2,'map':'Overmap'},{'partition':3,'map':'SH_Arrakeen'},{'partition':9,'map':'CB_Story_Test'}]}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'settings_request') as request:
            for target in ('2','3','9'):
                for action in ('map-settings.read','map-settings.write'):
                    with self.assertRaisesRegex(ValueError,'only to Hagga Basin, Polar Sink, and Deep Desert'):
                        manager.dispatch({'action':action,'target':target,'file':'server'},Mock())
            request.assert_not_called()

    def test_polar_sink_partition_accepts_custom_server_settings(self):
        state = {'id': 'a'*32, 'worldPlan': {'games': [{'partition': 8, 'map': 'PolarCap_1'}]}}
        with patch.object(manager, 'project_state', return_value=state),              patch.object(manager, 'settings_request', return_value={'overridden': True, 'changed': True}) as request,              patch.object(manager, 'save'):
            for action in ('map-settings.read', 'map-settings.write'):
                result = manager.dispatch({'action': action, 'target': '8', 'file': 'server'}, Mock())
                self.assertTrue(result['adapterReady'])
                self.assertEqual(request.call_args.args[2]['action'], action.replace('map-settings', 'maps'))

    def test_global_target_uses_existing_global_read_and_guarded_write(self):
        state={'id':'a'*32,'worldPlan':{'games':[]}}
        current={'fileExists':True,'raw':'global','revision':'a'*64}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'read_settings',return_value=current),patch.object(manager,'write_settings',return_value=current) as write:
            result=manager.dispatch({'action':'map-settings.read','target':'global','file':'server'},Mock())
            self.assertEqual(result['raw'],'global')
            self.assertFalse(result['overridden'])
            manager.dispatch({'action':'map-settings.write','target':'global','file':'server','revision':'a'*64,'raw':'new','inherit':False},Mock())
            self.assertEqual(write.call_args.args[2],{'file':'server','revision':'a'*64,'raw':'new','expectedExists':True})
            with self.assertRaisesRegex(ValueError,'cannot inherit'):
                manager.dispatch({'action':'map-settings.write','target':'global','file':'server','inherit':True},Mock())

    def test_foreign_partition_and_legacy_adapter_cannot_receive_writes(self):
        state={'id':'a'*32,'worldPlan':{'games':[{'partition':1,'map':'Survival_1'}]},'services':{'game-1':{'id':'own'}}}
        engine=Mock(spec=['assert_owned'])
        engine.assert_owned.return_value={'Config':{'Env':[]},'State':{'Status':'exited'}}
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'settings_request') as request:
            with self.assertRaisesRegex(ValueError,'from this world'):manager.dispatch({'action':'map-settings.write','target':'8','file':'server'},engine)
            with self.assertRaisesRegex(ValueError,'Update this map adapter'):manager.dispatch({'action':'map-settings.write','target':'1','file':'server'},engine)
            request.assert_not_called()

    def test_saved_map_stays_pending_until_new_map_process_starts(self):
        state={'id':'a'*32,'worldPlan':{'games':[{'partition':1,'map':'Survival_1'}]},'services':{'game-1':{'id':'own'}}}
        engine=Mock(spec=['assert_owned'])
        observed={'Config':{'Env':['DST_MAP_SETTINGS_VERSION=1']},'State':{'Status':'running','StartedAt':'2026-11-08T00:00:00Z'}}
        engine.assert_owned.return_value=observed
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'save'),patch.object(manager,'settings_request',return_value={'changed':True}):
            self.assertTrue(manager.dispatch({'action':'map-settings.write','target':'1','file':'server'},engine)['pendingRestart'])
            self.assertTrue(manager.dispatch({'action':'map-settings.read','target':'1','file':'server'},engine)['pendingRestart'])
            observed['State']['StartedAt']='2099-01-01T00:00:00Z'
            self.assertFalse(manager.dispatch({'action':'map-settings.read','target':'1','file':'server'},engine)['pendingRestart'])

    def test_global_edit_marks_maps_with_partial_overrides_pending_too(self):
        state={'id':'a'*32,'globalSettingsPending':{'server':2000000000},'worldPlan':{'games':[{'partition':1,'map':'Survival_1'}]},'services':{'game-1':{'id':'own'}}}
        engine=Mock(spec=['assert_owned'])
        observed={'Config':{'Env':['DST_MAP_SETTINGS_VERSION=1']},'State':{'Status':'running','StartedAt':'2026-11-08T00:00:00Z'}}
        engine.assert_owned.return_value=observed
        with patch.object(manager,'project_state',return_value=state),patch.object(manager,'settings_request',return_value={'overridden':False}) as request:
            self.assertTrue(manager.dispatch({'action':'map-settings.read','target':'1','file':'server'},engine)['pendingRestart'])
            request.return_value={'overridden':True}
            self.assertTrue(manager.dispatch({'action':'map-settings.read','target':'1','file':'server'},engine)['pendingRestart'])
            request.return_value={'overridden':False};observed['State']['StartedAt']='2099-01-01T00:00:00Z'
            self.assertFalse(manager.dispatch({'action':'map-settings.read','target':'1','file':'server'},engine)['pendingRestart'])


if __name__=='__main__':unittest.main()
