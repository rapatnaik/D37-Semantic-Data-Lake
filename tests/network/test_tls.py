"""Real loopback TLS: reject an unknown CA, accept only an explicitly supplied CA."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from agents.investigator.model import NRPModel, transient_error
from agents.investigator.tls import CertificateTrustError


class TLSAcceptance(unittest.TestCase):
    def test_unknown_certificate_is_rejected_and_explicit_ca_is_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cert, key = root / 'cert.pem', root / 'key.pem'
            ca, ca_key, request = root / 'ca.pem', root / 'ca.key', root / 'server.csr'
            extensions = root / 'extensions.cnf'
            extensions.write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost,IP:127.0.0.1\n')
            commands = [
                ['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                 '-subj', '/CN=D37 Test CA', '-addext', 'basicConstraints=critical,CA:TRUE',
                 '-keyout', str(ca_key), '-out', str(ca)],
                ['openssl', 'req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=localhost',
                 '-keyout', str(key), '-out', str(request)],
                ['openssl', 'x509', '-req', '-in', str(request), '-CA', str(ca), '-CAkey', str(ca_key),
                 '-CAcreateserial', '-days', '1', '-extfile', str(extensions), '-out', str(cert)],
            ]
            for command in commands:
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=15)
            class Handler(BaseHTTPRequestHandler):
                received = 0
                def handle(self):
                    try:
                        super().handle()
                    except ConnectionResetError:
                        # An untrusted peer can close immediately after the TLS handshake.
                        pass
                def do_POST(self):
                    Handler.received += 1
                    self.rfile.read(int(self.headers['Content-Length']))
                    body = json.dumps({'choices': [{'message': {'content': '{"actions":[],"recommendations":[]}'}}]}).encode()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                def log_message(self, *args):
                    pass
            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                endpoint = f'https://127.0.0.1:{server.server_port}/v1/chat/completions'
                with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}):
                    os.environ.pop('SSL_CERT_FILE', None)
                    os.environ.pop('SSL_CERT_DIR', None)
                    with self.assertRaises(CertificateTrustError) as failure:
                        NRPModel(endpoint=endpoint).complete(phase='investigate', context={}, timeout=5)
                    self.assertFalse(transient_error(failure.exception))
                    self.assertEqual(Handler.received, 0)
                    os.environ['SSL_CERT_FILE'] = str(ca)
                    reply = NRPModel(endpoint=endpoint).complete(phase='investigate', context={}, timeout=5)
                    self.assertEqual(reply, {'actions': [], 'recommendations': []})
                    self.assertEqual(Handler.received, 1)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == '__main__':
    unittest.main()
