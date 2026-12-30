from pathlib import Path
import socket
import subprocess
import shutil
import ssl
import sys
import tempfile
import threading
import unittest
sys.path.insert(0,str(Path(__file__).parent))
from connection_services import RABBITMQ_CLI_ENV, RABBITMQ_CLI_ENV_PATH, RABBITMQ_PING, ensure_tls, queue_spec


class ConnectionTests(unittest.TestCase):
    def test_queue_provisions_cli_profile_with_original_health_check(self):
        broker = {'configs': {'system': 'auth_backends.1 = $(RMQ_AUTH_BACKEND_1)'},
                  'plugins': {'system': ['rabbitmq_management', 'rabbitmq_prometheus',
                                         'rabbitmq_auth_backend_http', 'rabbitmq_auth_backend_cache']}}
        template = {'world': {'spec': {'utilities': {'messageQueues': {'templates': [
            {'metadata': {'name': role}, 'spec': broker} for role in ('admin', 'game')
        ]}}}}}
        plan = {'names': {'rmq-admin': 'admin', 'rmq-game': 'game', 'text-router': 'router'},
                'ports': {'rmq-admin': 7778, 'rmq-game': 7779, 'rmq-game-http': 7780}}
        tls = {name: b'fixture' for name in ('ca.pem', 'cert.pem', 'key.pem')}
        for role in ('rmq-admin', 'rmq-game'):
            with self.subTest(role=role):
                result = queue_spec(role, plan, template, tls)
                self.assertEqual(result['health']['Test'], list(RABBITMQ_PING))
                self.assertEqual(result['health']['Interval'], 10_000_000_000)
                self.assertEqual(result['files'][RABBITMQ_CLI_ENV_PATH]['data'], RABBITMQ_CLI_ENV)
                self.assertNotIn('RABBITMQ_SERVER_ERL_ARGS', result['environment'])

    @unittest.skipUnless(shutil.which('sh'), 'Shell is required to verify CLI-only configuration')
    def test_profile_only_changes_stock_ping_and_keeps_existing_cli_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / 'rabbitmq-env.conf'
            profile.write_text(RABBITMQ_CLI_ENV, encoding='utf-8', newline='\n')
            script = 'profile=$1; shift; RABBITMQ_CTL_ERL_ARGS=fixture; . "$profile"; printf "%s" "$RABBITMQ_CTL_ERL_ARGS"'
            for exe, args, changes in (
                ('/opt/rabbitmq/sbin/rabbitmq-diagnostics', ('-q', 'ping'), True),
                ('/opt/rabbitmq/sbin/rabbitmq-diagnostics', ('-q', 'status'), False),
                ('/opt/rabbitmq/sbin/rabbitmq-server', (), False),
            ):
                with self.subTest(exe=exe, args=args):
                    output = subprocess.check_output(['sh', '-ec', script, exe, str(profile), *args], text=True)
                    if changes:
                        self.assertTrue(output.startswith('fixture '))
                        self.assertIn('+S 1:1', output)
                    else:
                        self.assertEqual(output, 'fixture')

    def test_generated_chain_passes_strict_tls_hostname_and_key_usage_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'tls'
            first=ensure_tls(root,'dst-test-rmq-game','127.0.0.1')
            second=ensure_tls(root,'dst-test-rmq-game','127.0.0.1')
            self.assertEqual(first,second)
            server=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(root/'cert.pem',root/'key.pem')
            client=ssl.create_default_context(cafile=root/'ca.pem')
            client.verify_flags|=ssl.VERIFY_X509_STRICT
            errors=[]
            with socket.socket() as listener:
                listener.bind(('127.0.0.1',0)); listener.listen(1);listener.settimeout(5)
                def serve():
                    try:
                        connection,_=listener.accept()
                        with server.wrap_socket(connection,server_side=True) as stream: stream.sendall(b'DST')
                    except Exception as error:errors.append(error)
                thread=threading.Thread(target=serve,daemon=True);thread.start()
                with client.wrap_socket(socket.socket(),server_hostname='127.0.0.1') as stream:
                    stream.settimeout(5);stream.connect(listener.getsockname())
                    self.assertEqual(stream.recv(3),b'DST')
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
            self.assertEqual((root/'key.pem').stat().st_mode&0o777,0o600)
            self.assertEqual((root/'ca-key.pem').stat().st_mode&0o777,0o600)
            with self.assertRaises(ValueError):ensure_tls(root,'another-host','127.0.0.1')


if __name__=='__main__':unittest.main()
