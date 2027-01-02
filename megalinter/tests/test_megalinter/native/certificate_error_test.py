import sys
import unittest

from megalinter.native import methods
from megalinter.native.context import NativeError


class CertificateErrorTest(unittest.TestCase):
    def failure_message(self, output):
        script = f"import sys; print({output!r}); sys.exit(1)"
        with self.assertRaises(NativeError) as raised:
            methods.run_command([sys.executable, "-c", script], None, cwd=None)
        return str(raised.exception)

    def test_certificate_errors_explain_how_to_trust_the_system_certificates(self):
        for output in (
            "invalid peer certificate: UnknownIssuer",
            "npm error code SELF_SIGNED_CERT_IN_CHAIN",
            "npm error code UNABLE_TO_GET_ISSUER_CERT_LOCALLY",
        ):
            with self.subTest(output=output):
                message = self.failure_message(output)
                self.assertIn(output, message)
                self.assertTrue(message.endswith(methods.CERTIFICATE_ERROR_HELP))

    def test_other_errors_get_no_certificate_help(self):
        self.assertNotIn("UV_NATIVE_TLS", self.failure_message("No solution found"))
