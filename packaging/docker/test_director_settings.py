import unittest
from unittest.mock import Mock

import director_settings


STOCK = (
    '[ Database ]\r\npassword=preserved\r\n'
    '[ Battlegroup ]\r\nIncomingCharacterTransfers=0 ;; policy\r\n'
    'AcceptOutgoingCharacterTransfers=true; outbound\r\n'
    '[ Survival_1 ]\r\nMinServers=2\r\n'
)


class DirectorSettingsTests(unittest.TestCase):
    def setUp(self):
        self.state = {'id': 'owned', 'services': {'director': {'id': 'direct', 'phase': 'prepared'}}}
        self.engine = Mock(spec=['read_director_config', 'assert_owned', 'upload_component_files'])
        self.engine.read_director_config.return_value = STOCK.encode()
        self.engine.assert_owned.return_value = {'State': {'Status': 'running'}}
        self.save = Mock()

    def edit(self, changes):
        revision = director_settings.read(self.state, self.engine)['revision']
        return director_settings.stage(self.state, self.engine, self.save, {'revision': revision, 'changes': changes})

    def test_stages_without_touching_the_running_director_and_reapplies_on_start(self):
        result = self.edit({'IncomingCharacterTransfers': '40', 'AcceptOutgoingCharacterTransfers': 'false'})
        self.assertTrue(result['restartRequired'])
        self.assertEqual(result['values']['IncomingCharacterTransfers'], '40')
        self.save.assert_called_once_with(self.state)
        director_settings.deploy_before_start(self.state, self.engine)
        self.engine.upload_component_files.assert_not_called()

        updated = STOCK.replace('=0 ;; policy', '=40 ;; policy').replace('=true; outbound', '=false ; outbound')
        self.engine.assert_owned.return_value = {'State': {'Status': 'exited'}}
        self.engine.read_director_config.side_effect = [STOCK.encode(), updated.encode(), updated.encode()]
        director_settings.deploy_before_start(self.state, self.engine)
        self.engine.upload_component_files.assert_called_once_with(
            'direct', 'owned', 'director', {director_settings.CONFIG_PATH: {'data': updated}},
        )
        self.assertFalse(director_settings.read(self.state, self.engine)['restartRequired'])

        # A replacement Director from the game update starts with the same
        # stock file and receives the saved policy.
        self.state['services']['director']['id'] = 'replacement'
        self.engine.read_director_config.side_effect = [STOCK.encode(), updated.encode()]
        director_settings.deploy_before_start(self.state, self.engine)
        self.assertEqual(self.engine.upload_component_files.call_args.args[0], 'replacement')

    def test_rejects_stale_drafts_and_non_transfer_settings(self):
        revision = director_settings.read(self.state, self.engine)['revision']
        with self.assertRaisesRegex(ValueError, 'supported Director transfer settings'):
            director_settings.stage(self.state, self.engine, self.save, {'revision': revision, 'changes': {'password': 'x'}})
        with self.assertRaisesRegex(ValueError, 'supported value'):
            self.edit({'IncomingCharacterTransfers': '40\n[Database]'})
        self.edit({'IncomingCharacterTransfers': '40'})
        with self.assertRaisesRegex(ValueError, 'settings changed'):
            director_settings.stage(self.state, self.engine, self.save, {'revision': revision, 'changes': {'IncomingCharacterTransfers': '10'}})

    def test_inserts_missing_field_and_preserves_unrelated_sections(self):
        ini = director_settings.overlay(STOCK, {'ForceIsWorldClosingSoon': 'true'})
        self.assertIn('[ Battlegroup ]\r\nForceIsWorldClosingSoon=true\r\n', ini)
        self.assertIn('[ Database ]\r\npassword=preserved\r\n', ini)
        self.assertIn('[ Survival_1 ]\r\nMinServers=2\r\n', ini)
        self.assertEqual(director_settings.configured(ini)['ForceIsWorldClosingSoon'], 'true')

    def test_readback_failure_stops_start_before_publishing_the_state(self):
        self.edit({'IncomingCharacterTransfers': '40'})
        self.engine.assert_owned.return_value = {'State': {'Status': 'created'}}
        with self.assertRaisesRegex(ValueError, 'could not be verified'):
            director_settings.deploy_before_start(self.state, self.engine)
        self.assertNotIn('directorIni', self.state)
        self.assertEqual(self.state['directorTransferOverrides'], {'IncomingCharacterTransfers': '40'})

    def test_existing_installation_repairs_hagga_on_start_without_saved_transfer_rules(self):
        self.state['worldPlan'] = {'maps': [{'map': 'Survival_1'}]}
        self.engine.assert_owned.return_value = {'State': {'Status': 'exited'}}
        updated = STOCK + '[ InstancingModes ]\r\nSurvival_1=Dimension\r\n'
        self.engine.read_director_config.side_effect = [STOCK.encode(), updated.encode()]
        director_settings.deploy_before_start(self.state, self.engine)
        self.engine.upload_component_files.assert_called_once_with(
            'direct', 'owned', 'director', {director_settings.CONFIG_PATH: {'data': updated}},
        )
        self.assertEqual(director_settings.configured(updated), director_settings.configured(STOCK))
