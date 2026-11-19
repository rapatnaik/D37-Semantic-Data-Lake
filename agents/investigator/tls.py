"""Verified TLS using native trust plus bundled public roots; no global patching."""
import os
import ssl


class CertificateTrustError(RuntimeError):
    """The peer identity could not be established; retrying cannot fix trust."""


def client_context():
    import certifi
    import truststore
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=certifi.where())
    if os.environ.get('SSL_CERT_FILE') or os.environ.get('SSL_CERT_DIR'):
        context.load_verify_locations(cafile=os.environ.get('SSL_CERT_FILE'),
                                      capath=os.environ.get('SSL_CERT_DIR'))
    return context
