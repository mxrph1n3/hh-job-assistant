"""Verified HTTPS using system trust plus the bundled public CA roots."""
import ssl
import certifi
import truststore


def telegram_ssl_context():
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=certifi.where())
    return context
