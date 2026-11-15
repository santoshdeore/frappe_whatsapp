import unittest
from unittest.mock import MagicMock, patch

import frappe

from frappe_whatsapp.frappe_whatsapp.doctype.whatsapp_message import whatsapp_message as message_module


class TestWhatsAppMessageLifecycle(unittest.TestCase):

    def setUp(self):
        self.old_flags = getattr(frappe.local, "flags", None)
        frappe.local.flags = frappe._dict()
        self.addCleanup(self.restore_flags)

        self.account = MagicMock()
        self.account.url = "https://graph.facebook.com"
        self.account.version = "v18.0"
        self.account.phone_id = "123456789"
        self.account.get_password.return_value = "test-token"

        self.doc = MagicMock()
        self.doc.flags = frappe._dict({"inbox_deferred_send": True})
        self.doc.whatsapp_account = "Test Account"
        self.doc.message_id = None

        self.get_doc_patcher = patch.object(
            message_module.frappe,
            "get_doc",
            return_value=self.account,
        )
        self.get_doc_patcher.start()
        self.addCleanup(self.get_doc_patcher.stop)

    def restore_flags(self):
        if self.old_flags is None:
            try:
                del frappe.local.flags
            except AttributeError:
                pass
        else:
            frappe.local.flags = self.old_flags

    def notify(self):
        message_module.WhatsAppMessage.notify(
            self.doc,
            {"messaging_product": "whatsapp"},
        )

    @patch.object(message_module, "make_post_request")
    def test_meta_accepted_with_message_id(self, post):
        post.return_value = {
            "messages": [{"id": "wamid.test-001"}]
        }

        self.notify()

        self.assertEqual(self.doc.message_id, "wamid.test-001")
        self.assertEqual(self.doc.flags.inbox_send_outcome, "META_ACCEPTED")

    @patch.object(message_module.frappe, "log_error")
    @patch.object(message_module, "make_post_request")
    def test_structured_meta_4xx_is_failed(self, post, log_error):
        response = MagicMock()
        response.status_code = 400
        response.json.return_value = {
            "error": {
                "code": 131026,
                "message": "Message undeliverable",
            }
        }
        frappe.local.flags.integration_request = response

        error = RuntimeError("Meta rejected request")
        error.response = response
        post.side_effect = error

        with self.assertRaises(RuntimeError):
            self.notify()

        self.assertEqual(self.doc.flags.inbox_send_outcome, "FAILED")
        self.assertEqual(self.doc.status, "Failed")
        log_error.assert_called_once()

    @patch.object(message_module.frappe, "log_error")
    @patch.object(message_module, "make_post_request")
    def test_network_timeout_is_unknown(self, post, log_error):
        post.side_effect = TimeoutError("Network timeout")

        with self.assertRaises(TimeoutError):
            self.notify()

        self.assertEqual(self.doc.flags.inbox_send_outcome, "UNKNOWN")
        self.assertEqual(self.doc.status, "Unknown")
        log_error.assert_called_once()

    @patch.object(message_module.frappe, "log_error")
    @patch.object(message_module, "make_post_request")
    def test_missing_message_id_is_unknown(self, post, log_error):
        post.return_value = {"messages": [{}]}

        with self.assertRaises(RuntimeError):
            self.notify()

        self.assertEqual(self.doc.flags.inbox_send_outcome, "UNKNOWN")
        self.assertEqual(self.doc.status, "Unknown")
        log_error.assert_called_once()

    @patch("requests.adapters.HTTPAdapter")
    @patch("requests.Session")
    @patch.object(message_module, "make_post_request")
    def test_inbox_http_retries_are_disabled(
        self, post, session_class, adapter_class
    ):
        post.return_value = {
            "messages": [{"id": "wamid.test-002"}]
        }

        session = session_class.return_value
        adapter = adapter_class.return_value

        self.notify()

        adapter_class.assert_called_once_with(max_retries=0)
        session.mount.assert_any_call("https://", adapter)
        session.mount.assert_any_call("http://", adapter)

        kwargs = post.call_args.kwargs
        self.assertIs(kwargs["session"], session)
        self.assertEqual(kwargs["timeout"], (5, 30))
        session.close.assert_called_once()

    @patch.object(message_module, "make_post_request")
    def test_normal_send_does_not_use_inbox_session(self, post):
        self.doc.flags = frappe._dict()
        post.return_value = {
            "messages": [{"id": "wamid.normal-001"}]
        }

        self.notify()

        self.assertEqual(self.doc.message_id, "wamid.normal-001")
        self.assertNotIn("inbox_send_outcome", self.doc.flags)
        self.assertNotIn("session", post.call_args.kwargs)
        self.assertNotIn("timeout", post.call_args.kwargs)

    @patch.object(message_module.frappe, "log_error")
    @patch.object(message_module, "make_post_request")
    def test_normal_send_failure_retains_failed_behavior(
        self, post, log_error
    ):
        self.doc.flags = frappe._dict()
        post.side_effect = RuntimeError("Normal send failed")

        with self.assertRaises(RuntimeError):
            self.notify()

        self.assertEqual(self.doc.status, "Failed")
        self.assertNotIn("inbox_send_outcome", self.doc.flags)
        log_error.assert_called_once()



    def test_normal_insert_dispatches_message(self):
        doc = MagicMock()
        doc.flags = frappe._dict()
        doc.template = None

        message_module.WhatsAppMessage.before_insert(doc)

        doc.send_outgoing.assert_called_once_with()
        doc.create_whatsapp_profile.assert_called_once_with()

    def test_deferred_inbox_insert_does_not_dispatch(self):
        doc = MagicMock()
        doc.flags = frappe._dict({"inbox_deferred_send": True})
        doc.template = None

        message_module.WhatsAppMessage.before_insert(doc)

        doc.send_outgoing.assert_not_called()
        doc.create_whatsapp_profile.assert_called_once_with()


    def _standard_template_fixture(self):
        template = frappe._dict({
            "actual_name": "approved_template",
            "template_name": "approved_template",
            "language_code": "en_US",
            "sample_values": "Customer",
            "field_names": "customer_name",
            "header_type": None,
            "buttons": [],
            "sample": None,
        })

        doc = MagicMock()
        doc.flags = frappe._dict()
        doc.template = "Test Template"
        doc.to = "919876543210"
        doc.product_catalog_json = None
        return doc, template

    @patch.object(message_module, "format_number", return_value="919876543210")
    def test_standard_template_uses_body_param(self, format_number):
        doc, template = self._standard_template_fixture()
        doc.notify = MagicMock()
        doc.body_param = '{"customer_name": "Asha"}'

        with patch.object(
            message_module.frappe, "get_doc", return_value=template
        ):
            message_module.WhatsAppMessage.send_template(doc)

        doc.notify.assert_called_once()
        payload = doc.notify.call_args.args[0]
        self.assertEqual(
            payload["template"]["components"][0],
            {
                "type": "body",
                "parameters": [{"type": "text", "text": "Asha"}],
            },
        )
        self.assertEqual(doc.template_parameters, '["Asha"]')

    @patch.object(message_module, "format_number", return_value="919876543210")
    def test_standard_template_uses_custom_ref_doc(self, format_number):
        doc, template = self._standard_template_fixture()
        doc.notify = MagicMock()
        doc.body_param = None
        doc.flags.custom_ref_doc = {"customer_name": "SDC Customer"}

        with patch.object(
            message_module.frappe, "get_doc", return_value=template
        ):
            message_module.WhatsAppMessage.send_template(doc)

        doc.notify.assert_called_once()
        payload = doc.notify.call_args.args[0]
        self.assertEqual(
            payload["template"]["components"][0]["parameters"],
            [{"type": "text", "text": "SDC Customer"}],
        )
        self.assertEqual(doc.template_parameters, '["SDC Customer"]')


if __name__ == "__main__":
    unittest.main()
