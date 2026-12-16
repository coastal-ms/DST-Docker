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
        self.state['worldId'] = 'sh-example'
        self.maps = [{'map': 'Survival_1', 'partitions': [1, 2], 'memoryBytes': 2 * 1024 ** 3}]
        self.state['worldPlan'] = {
            'profile': {'address': '192.0.2.10', 'region': 'North America', 'gamePortBase': 7777},
            'maps': [],
        }
        self.template = {
            'apiVersion': 'igw.funcom.com/v1', 'kind': 'BattleGroup',
            'spec': {
                'utilities': {
                    'director': {'spec': {'configFiles': {'files': {'director.ini': ''}}}},
                    'serverGateway': {'spec': {'envVars': [
                        {'name': 'HOST_DATACENTER_ID', 'value': 'template'},
                        {'name': 'HOST_DATACENTER_IP_ADDRESS', 'value': 'template'},
                        {'name': 'FuncomLiveServices__ServiceAuthToken', 'value': 'test-secret-value'},
                    ]}},
                },
                'serverGroup': {'template': {'spec': {'sets': [
                    {'map': 'Survival_1', 'resources': {'limits': {'memory': '1Gi'}}},
                ]}}},
            },
        }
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

    def test_yaml_stages_native_values_without_exposing_or_replacing_managed_settings(self):
        self.state["worldPlan"]["maps"] = self.maps
        source = STOCK + 'MaxParties=9\r\nInstanceScalingThrottlingSeconds=30 ; preserve\r\n'
        self.engine.read_director_config.return_value = source.encode()
        snapshot = director_settings.director_yaml(source, self.state, '', self.template)
        for hidden in ('password', 'incomingcharactertransfers', 'minservers', 'maxparties'):
            self.assertNotIn(hidden, snapshot['yaml'])
        self.assertIn('InstanceScalingThrottlingSeconds=30', snapshot['yaml'])
        request = {'revision': snapshot['revision'], 'yaml': snapshot['yaml'].replace('=30', '=45')}
        result = director_settings.stage_yaml(self.state, self.engine, self.save, request, '', self.template)
        self.assertTrue(result['restartRequired'])
        self.engine.upload_component_files.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'changed'):
            director_settings.stage_yaml(self.state, self.engine, self.save, request, '', self.template)

        self.edit({'IncomingCharacterTransfers': '40'})
        self.engine.assert_owned.return_value = {'State': {'Status': 'exited'}}
        updated = (source.replace('=30 ;', '=45 ;').replace('=0 ;;', '=40 ;;')
                   + '[ InstancingModes ]\r\nSurvival_1=Dimension\r\n')
        self.engine.read_director_config.side_effect = [source.encode(), updated.encode()]
        director_settings.deploy_before_start(self.state, self.engine)
        self.engine.upload_component_files.assert_called_once_with(
            'direct', 'owned', 'director', {director_settings.CONFIG_PATH: {'data': updated}},
        )
        self.assertFalse(director_settings.director_yaml(updated, self.state, '', self.template)['restartRequired'])

    def test_sparse_container_uses_official_defaults_and_stages_only_modified_values(self):
        self.state["worldPlan"]["maps"] = self.maps
        from unittest.mock import patch

        deployed = '[ Battlegroup ]\nAuthorizationPreset=BattlegroupInternal\n'
        stock = '[ Battlegroup ]\nDbFetchInterval=1000\nQueueProcessInterval=200\n[ Logging ]\nLevel=Info\n'
        self.engine.read_director_config.return_value = deployed.encode()
        snapshot = director_settings.director_yaml(deployed, self.state, stock, self.template)
        self.assertIn('kind: BattleGroup', snapshot['yaml'])
        self.assertIn('HOST_DATACENTER_IP_ADDRESS', snapshot['yaml'])
        self.assertIn('advertisedPlayerAddress: 192.0.2.10', snapshot['yaml'])
        self.assertIn('memory: 2048Mi', snapshot['yaml'])
        self.assertNotIn('test-secret-value', snapshot['yaml'])
        self.assertIn('dst-template-placeholder', snapshot['yaml'])
        with self.assertRaisesRegex(ValueError, 'IP configurations'):
            director_settings.stage_yaml(self.state, self.engine, self.save,
                                         {'revision': snapshot['revision'],
                                          'yaml': snapshot['yaml'].replace('192.0.2.10', '192.0.2.11')},
                                         stock, self.template)
        self.assertIn('DbFetchInterval=1000', snapshot['yaml'])
        self.assertIn('Level=Info', snapshot['yaml'])
        self.assertNotIn('AuthorizationPreset', snapshot['yaml'])
        request = {'revision': snapshot['revision'], 'yaml': snapshot['yaml'].replace('=1000', '=1250')}
        self.assertTrue(director_settings.stage_yaml(self.state, self.engine, self.save, request, stock, self.template)['restartRequired'])
        self.engine.assert_owned.return_value = {'State': {'Status': 'exited'}}
        expected = (deployed.replace('AuthorizationPreset=', 'DbFetchInterval=1250\nAuthorizationPreset=')
                    + '[ InstancingModes ]\nSurvival_1=Dimension\n')
        self.engine.read_director_config.side_effect = [deployed.encode(), expected.encode()]
        with patch.object(director_settings, 'read_stock_ini', return_value=stock):
            director_settings.deploy_before_start(self.state, self.engine)
        self.assertEqual(self.engine.upload_component_files.call_args.args[-1][director_settings.CONFIG_PATH]['data'],
                         expected)

    def test_yaml_rejects_added_or_removed_keys_and_duplicate_yaml_blocks(self):
        self.state["worldPlan"]["maps"] = self.maps
        source = STOCK + 'InstancesScalingThrottlingSeconds=30\r\n'
        self.engine.read_director_config.return_value = source.encode()
        snapshot = director_settings.director_yaml(source, self.state, '', self.template)
        document = snapshot['yaml']
        for invalid in (document + '  MinServers=10\n', 'director.ini: |\n', document + document):
            with self.subTest(document=invalid), self.assertRaises(ValueError):
                director_settings.stage_yaml(self.state, self.engine, self.save,
                                             {'revision': snapshot['revision'], 'yaml': invalid}, '', self.template)
        self.save.assert_not_called()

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
        self.state["worldPlan"]["maps"] = self.maps
        self.engine.assert_owned.return_value = {'State': {'Status': 'exited'}}
        updated = STOCK + '[ InstancingModes ]\r\nSurvival_1=Dimension\r\n'
        self.engine.read_director_config.side_effect = [STOCK.encode(), updated.encode()]
        director_settings.deploy_before_start(self.state, self.engine)
        self.engine.upload_component_files.assert_called_once_with(
            'direct', 'owned', 'director', {director_settings.CONFIG_PATH: {'data': updated}},
        )
        self.assertEqual(director_settings.configured(updated), director_settings.configured(STOCK))
