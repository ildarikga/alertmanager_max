import contextlib
import io
import os
import socket
import ssl
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError

import get_chat_id


class SetupDiagnosticsTest(unittest.TestCase):
    def test_failure_is_identified_without_exposing_token(self):
        cases = [
            (URLError(ssl.SSLCertVerificationError(1, "certificate verify failed")), "TLS_CERTIFICATE"),
            (URLError(socket.gaierror(-2, "Name not known")), "DNS"),
            (URLError(ConnectionRefusedError()), "CONNECTION_REFUSED"),
            (TimeoutError(), "TIMEOUT"),
            (ValueError("bad response secret-token"), "INVALID_RESPONSE"),
        ]
        for failure, expected in cases:
            with self.subTest(expected=expected):
                client = Mock()
                client.token = "secret-token"
                client.opener.open.side_effect = failure
                with patch.dict(os.environ, {"MAX_BOT_TOKEN": "secret-token"}), \
                     patch.object(get_chat_id, "MaxClient", return_value=client), \
                     contextlib.redirect_stdout(io.StringIO()), \
                     self.assertRaises(SystemExit) as result:
                    get_chat_id.main()
                self.assertIn(expected, str(result.exception))
                self.assertNotIn("secret-token", str(result.exception))


if __name__ == "__main__":
    unittest.main()
