"""The LDAP server's certificate is checked before a password is sent.

Uses the real ldap3 against a small LDAP server on this computer. Synthetic data only."""

import datetime
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

HOST = "ldap.example.test"
PASSWORD = b"zz-Synthetic-pass-1"
SUCCESS = b"\x0a\x01\x00\x04\x00\x04\x00"  # result code 0, no DN, no message


def _certificate(name, issuer=None, issuer_key=None):
    """A certificate for a server, or for an authority when there is no issuer."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    signer = issuer_key or key
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(subject).issuer_name(issuer.subject if issuer else subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=issuer is None, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, issuer is None, False, False, False), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
            .sign(signer, hashes.SHA256()))
    return cert, key


@pytest.fixture(scope="module")
def certificates(tmp_path_factory):
    folder = tmp_path_factory.mktemp("zz-certificates")
    authority, authority_key = _certificate("Zz Authority")
    for file, name in [("right", HOST), ("other-name", "other.example.test")]:
        cert, key = _certificate(name, authority, authority_key)
        (folder / f"{file}.pem").write_bytes(
            cert.public_bytes(serialization.Encoding.PEM)
            + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()))
    for file, cert in [("authority", authority), ("other-authority", _certificate("Zz Other")[0])]:
        (folder / f"{file}.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return folder


class LdapServer:
    """Answers StartTLS and accepts every bind. Keeps all it could read, as someone posing as the server would."""

    def __init__(self, certificate, start_tls):
        self.received = b""
        self.start_tls = start_tls
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(certificate)
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _answer(self, conn, operation):
        request = conn.recv(4096)
        self.received += request
        if request:
            # 30 <length> 02 01 <message id> ...: requests this small have a one-byte length and id
            body = b"\x02\x01" + request[4:5] + bytes([operation, len(SUCCESS)]) + SUCCESS
            conn.sendall(bytes([0x30, len(body)]) + body)

    def _serve(self):
        try:
            conn, _ = self.listener.accept()
            conn.settimeout(5)
            with conn:
                if self.start_tls:
                    self._answer(conn, 0x78)  # extended response
                with self.context.wrap_socket(conn, server_side=True) as secure:
                    self._answer(secure, 0x61)  # bind response
        except OSError:
            pass  # the client refused the certificate and hung up

    def close(self):
        # If no client came, accept() still waits, and on Linux closing the listener wouldn't end it.
        socket.create_connection(("127.0.0.1", self.port), timeout=5).close()
        self.thread.join(5)
        self.listener.close()
        assert not self.thread.is_alive()


@pytest.fixture
def connect(app_module, certificates, monkeypatch):
    """Sign in to a server with the given certificate; returns what the server received."""
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *args, **kwargs: real(
        "127.0.0.1" if host == HOST else host, *args, **kwargs))

    def run(certificate, ca_file, start_tls):
        server = LdapServer(certificates / f"{certificate}.pem", start_tls)
        settings = {**app_module.ldap_default_settings(), "start_tls": start_tls, "timeout_seconds": 5,
                    "server_uri": f"{'ldap' if start_tls else 'ldaps'}://{HOST}:{server.port}",
                    "ca_file": str(certificates / ca_file) if ca_file else ""}
        error = None
        try:
            app_module.ldap_connection(settings, "uid=zz", PASSWORD.decode()).unbind()
        except Exception as e:
            error = str(e)
        finally:
            server.close()
        return server.received, error
    return run


both = pytest.mark.parametrize("start_tls", [False, True], ids=["ldaps", "starttls"])


@both
def test_a_server_with_the_right_certificate_is_used(connect, start_tls):
    received, error = connect("right", "authority.crt", start_tls)
    assert error is None and PASSWORD in received


@both
def test_without_a_ca_file_the_systems_authorities_count(connect, certificates, monkeypatch, start_tls):
    monkeypatch.setenv("SSL_CERT_FILE", str(certificates / "authority.crt"))
    received, error = connect("right", "", start_tls)
    assert error is None and PASSWORD in received


@both
@pytest.mark.parametrize("certificate,ca_file,reason", [
    ("right", "", "CERTIFICATE_VERIFY_FAILED"),
    ("right", "other-authority.crt", "CERTIFICATE_VERIFY_FAILED"),
    ("other-name", "authority.crt", "doesn't match any name"),
])
def test_a_server_with_the_wrong_certificate_gets_no_password(connect, certificate, ca_file, reason, start_tls):
    received, error = connect(certificate, ca_file, start_tls)
    assert error and reason in error  # docs/TROUBLESHOOTING.md quotes these
    assert PASSWORD not in received


@both
def test_a_missing_ca_file_is_an_error(connect, start_tls):
    received, error = connect("right", "zz-missing.crt", start_tls)
    assert "LDAP CA file not found" in error
    assert received == b""


async def test_the_ca_file_can_be_set(client, make_user, headers, app_module):
    admin = headers(make_user("Admin"))
    resp = await client.put("/api/auth/ldap/settings", json={"ca_file": " /etc/zz/ca.crt "}, headers=admin)
    assert resp.status == 200
    assert (await resp.json())["settings"]["ca_file"] == "/etc/zz/ca.crt"
    assert app_module.ldap_settings_current()["ca_file"] == "/etc/zz/ca.crt"
