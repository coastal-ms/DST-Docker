import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import manager
import map_clocks as clocks
from settings_service import SavedSettings

BASE = '\ufeff[Other]\r\nm_StartTime=2\r\n[/Script/DuneSandbox.TimeOfDaySettings]\r\nm_StartTime=4.0\r\nm_bTimeOfDayEnabled=False\r\nOther=Keep'


def change(raw, **updates):
    current = clocks.read(raw)
    return clocks.edit(raw, {'revision': clocks.revision(current), 'clocks': {**current, **updates}})


class ClockTests(unittest.TestCase):
    def test_bounds_conflict_and_removal(self):
        self.assertEqual(clocks.read(BASE)['global'], 240)
        for value in [True, -2, 1440, 1.5, '1', 'a\nb']:
            with self.assertRaises(ValueError):
                change(BASE, Survival=value)
        with self.assertRaises(ValueError):
            clocks.edit(BASE, {'revision':'stale'})
        raw = change(BASE, Survival=-1)
        self.assertEqual(change(raw, Survival=None), BASE)
        for minute in [-1, 0, 1, 240, 1439]:
            raw = change(raw, **{'global':minute})
            self.assertEqual(clocks.read(raw)['global'], minute)
            self.assertIn('Other=Keep', raw)
            self.assertIn('[Other]\r\nm_StartTime=2', raw)
        self.assertEqual(clocks.read(change('[Other]\nKey=1', **{'global':0}))['global'], 0)

    def test_existing_managed_container_receives_launcher_before_start(self):
        engine = manager.Engine()
        component = 'game-38'
        observed = {'Config': {'Entrypoint':['/dst-game.sh'], 'Env':['DST_MAP_SETTINGS_VERSION=1'],
                               'Labels':{'io.dst.component':component}}, 'State':{'Status':'exited'}}
        engine.assert_owned = Mock(return_value=observed)
        engine.request = Mock()
        engine.upload_component_files = Mock()
        with patch.object(Path, 'read_bytes', return_value=b'new launcher'):
            engine.lifecycle('polar', 'world', 'start')
            engine.upload_component_files.assert_called_once_with('polar', 'world', component,
                {'dst-game.sh':{'data':b'new launcher','mode':0o555}})
            observed['State']['Status'] = 'running'
            engine.lifecycle('polar', 'world', 'start')
            engine.upload_component_files.assert_called_once()
            observed['State']['Status'] = 'exited'
            observed['Config']['Env'].append('DST_CLOCK_VERSION=1')
            observed['Config']['Labels']['io.dst.map'] = 'DeepDesert_1'
            engine.upload_component_files.reset_mock()
            engine.lifecycle('desert', 'world', 'start')
            engine.upload_component_files.assert_called_once()

    def test_polar_launcher_upgrade_and_rejected_clock(self):
        component = 'game-38'
        engine = manager.Engine()
        engine.assert_owned = Mock(return_value={'Config': {'Entrypoint':['/dst-game.sh'],
            'Env':['DST_MAP_SETTINGS_VERSION=1','DST_CLOCK_VERSION=1'],
            'Labels':{'io.dst.component':component,'io.dst.map':'PolarCap_1'}}, 'State':{'Status':'exited'}})
        engine.request = Mock()
        engine.upload_component_files = Mock()
        with patch.object(Path, 'read_bytes', return_value=b'fixture'):
            engine.lifecycle('polar','world','start')
        files = engine.upload_component_files.call_args.args[3]
        self.assertEqual(set(files), {'dst-game.sh'})
        state = {'id':'world', 'worldPlan':{'games':[{'map':'PolarCap_1','partition':38}]},
                 'services':{component:{'id':'polar'}}}
        engine.assert_owned.return_value['State']['Status'] = 'running'
        engine.exec_internal = Mock()
        self.assertNotIn('PolarCap',clocks.describe(state,engine,BASE)['status'])
        engine.exec_internal.assert_not_called()

    def test_legacy_clock_cleanup_is_polar_only(self):
        source = Path(__file__).with_name('native-game.sh').read_text()
        fragment = source[source.index('if [ "$family" = PolarCap ]'):source.index('# The custom retail INI')]
        with tempfile.TemporaryDirectory() as folder:
            fragment = fragment.replace('/home/dune/server/DuneSandbox/Content/Paks',folder)
            names = ['pakchunk998-DSTPolarClock-LinuxServer_P.' + ext for ext in ('pak','ucas','utoc')]
            for name in names + ['stock.pak']:
                (Path(folder)/name).touch()
            for family, count in [('Survival',4),('PolarCap',1),('PolarCap',1)]:
                subprocess.run(['sh','-ec',fragment],env={**os.environ,'family':family},check=True)
                self.assertEqual(len(list(Path(folder).iterdir())),count)
                self.assertTrue((Path(folder)/'stock.pak').exists())

    def test_legacy_polar_lock(self):
        legacy = BASE + '\n;DST-Clock PolarCap 240\n'
        self.assertNotIn('PolarCap', clocks.read(legacy))
        self.assertNotIn('PolarCap', change(legacy, Survival=1080))
        with self.assertRaises(ValueError):
            change(BASE, PolarCap=240)

    def test_launch(self):
        source = Path(__file__).with_name('native-game.sh').read_text()
        fragment = source[source.index('# Only change the private snapshot'):source.index('ln -sfn "$effective"')]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'UserGame.ini'
            for original in [BASE, '[Else]\nOther=Keep\n']:
                raw = change(original, DeepDesert=1439, Survival=0)
                for target, minute in [('PolarCap_1',-1), ('DeepDesert_2',1439), ('Survival_1',0),
                                       ('Overmap',clocks.read(original)['global'])]:
                    if target == 'PolarCap_1' and original == BASE:
                        raw_input = raw + '\n;DST-Clock PolarCap 240\n'
                    else:
                        raw_input = raw
                    path.write_bytes(raw_input.encode())
                    subprocess.run(['sh','-ec',fragment,'test',target],env={**os.environ,'effective':folder},check=True)
                    result = path.read_text()
                    self.assertEqual(clocks.read(result)['global'],minute)
                    self.assertIn('Other=Keep',result)
                    if target == 'Overmap':
                        self.assertEqual(path.read_bytes(),raw.encode())

    def test_manager_save_and_running_status(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'UserSettings').mkdir()
            game = root/'UserSettings/UserGame.ini'
            game.write_bytes(BASE.encode())
            store = SavedSettings(root)
            maps = [{'map':'Survival_1','partition':1},{'map':'PolarCap_1','partition':38}]
            state = {'id':'a'*32, 'worldPlan':{'games':maps}, 'services':{'game-1':{'id':'a'},'game-38':{'id':'b'}}}
            engine = Mock(spec=manager.Engine)
            engine.assert_owned.return_value = {'State':{'Status':'running'}}
            engine.exec_internal.return_value = BASE
            def settings(state,engine,payload,**kwargs):
                return store.dispatch(payload)
            with patch.object(manager,'project_state',return_value=state), patch.object(manager,'settings_request',side_effect=settings):
                before = manager.dispatch({'action':'clocks.read'},engine)
                request = {'action':'clocks.write','revision':before['revision'],'clocks':{**before['clocks'],'DeepDesert':-1}}
                saved = manager.dispatch(request,engine)
                self.assertEqual(saved['status'],{'Survival':'loaded','DeepDesert':'stopped'})
                self.assertEqual(saved['clocks']['DeepDesert'],-1)
                with self.assertRaises(ValueError):
                    manager.dispatch(request,engine)
                self.assertTrue(store.backups())
                self.assertIn('Other=Keep',game.read_text())
