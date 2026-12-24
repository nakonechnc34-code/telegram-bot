"""Opt-in building blocks for an independently authenticated TLS transport.

This module is not connected to production. Never use an HTTP header or a
private peer address as a substitute for a verified TLS connection.
"""
import hashlib
import hmac
import re
import ssl


_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_TLS_VERSIONS = {"TLSv1.2", "TLSv1.3"}


def server_context(certfile, keyfile, client_ca):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(cafile=client_ca)
    context.load_cert_chain(certfile, keyfile)
    return context


def client_context(certfile, keyfile, server_ca):
    # A new context with only the explicitly provisioned dedicated CA.
    # Do NOT use a broad trust store for this separate point-to-point channel.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    context.load_verify_locations(cafile=server_ca)
    context.load_cert_chain(certfile, keyfile)
    return context


def actual_mtls_identity(request, expected_host, pinned_client_fingerprint):
    """Call only on a listener created with server_context(), before bearer auth."""
    if not isinstance(pinned_client_fingerprint, str) or not _FINGERPRINT.fullmatch(pinned_client_fingerprint):
        return False
    if not isinstance(expected_host, str) or not expected_host:
        return False
    try:
        # The HTTP Host header is a route constraint, not a proof of TLS.
        if (request.headers.getall("Host", []) != [expected_host]
                or request.host != expected_host
                or not request.secure or request.transport is None):
            return False
        tls = request.transport.get_extra_info("ssl_object")
        if not isinstance(tls, (ssl.SSLObject, ssl.SSLSocket)):
            return False
        if (tls.version() not in _TLS_VERSIONS
                or tls.context.verify_mode != ssl.CERT_REQUIRED):
            return False
        peer_der = tls.getpeercert(binary_form=True)
        if not peer_der:
            return False
        return hmac.compare_digest(hashlib.sha256(peer_der).hexdigest(),
                                   pinned_client_fingerprint)
    except (ValueError, TypeError, OSError, AttributeError, ssl.SSLError):
        return False
