import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location('atlas_transport', Path(__file__).with_name('map-observer-client.py'))
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


class LiveTransportTests(unittest.TestCase):
    def tearDown(self):
        client._connection = client._config = None

    def test_reuse_read_only_connection_and_stop_for_maintenance(self):
        with tempfile.TemporaryDirectory() as folder:
            database, driver = MagicMock(), MagicMock()
            database.CONFIG = Path(folder)/'config.json'
            database.load_config.return_value = ({'host':'db','database':'test','user':'reader'}, 'example')
            connection = driver.connect.return_value
            connection.closed = False
            connection.execute.return_value.fetchone.return_value = ('{"readOnly":"on"}',)
            with patch.dict(sys.modules, {'database':database,'psycopg':driver}):
                for _ in range(2):
                    self.assertEqual(client.snapshot('SELECT 1'), {'readOnly':'on'})
                driver.connect.assert_called_once()
                self.assertIs(connection.read_only, True)
                (Path(folder)/'docker-maintenance.json').write_text(json.dumps({'active':True}))
                with self.assertRaises(RuntimeError):
                    client.snapshot('SELECT 1')
                self.assertEqual(connection.execute.call_count,2)
                connection.close.assert_called_once()

    def test_separate_map_sockets_and_binary_batches(self):
        with patch.object(client,'observe') as observe:
            for folder,region in [('bundle','DeepDesert'),('hagga','HaggaBasin'),('polar','PolarCap_1')]:
                client.batch(Path(folder),'reader',b'\x00\xff',5)
                observe.assert_called_with(region,'reader',b'\x00\xff',5)

    def test_reject_checkpoint_when_pid_reused_during_check(self):
        with patch.object(client,'running_maps',side_effect=[{'DeepDesert':(8,'1')},{'DeepDesert':(8,'2')}]), patch.object(client,'observe') as read:
            read.return_value.stdout = b'abc  exe'
            self.assertIsNone(client.build_for('DeepDesert',{'pid':8,'startTime':'1'}))

    def test_partition_batch_never_uses_the_default_map_socket(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(client,'observe') as observe:
            (Path(folder)/'runtime-context.json').write_text('{"partition":101}')
            client.batch(Path(folder),'reader',b'',5)
            observe.assert_called_once_with('DeepDesert','reader',b'',5,'101')
