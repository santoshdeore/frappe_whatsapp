import hashlib
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from frappe_whatsapp.frappe_whatsapp.api import central_inbox as inbox


class TestMarketingTemplateDBReservation(unittest.TestCase):

    REQUEST_ID = "request-id-123456789"
    PHONE = "919876543210"

    def setUp(self):
        self.mock_db = MagicMock()
        self.mock_db.exists.return_value = True
        frappe.local.db = self.mock_db
        self.addCleanup(delattr, frappe.local, "db")

        frappe.local.session = SimpleNamespace(user="test@example.com")
        self.addCleanup(delattr, frappe.local, "session")

        self.cache = MagicMock()
        self.cache.make_key.return_value = b"test-request-key"
        self.cache.get.return_value = None

        self.template = SimpleNamespace(
            name="TEST-MARKETING",
            category="MARKETING",
            status="APPROVED",
            template="Hello customer",
            template_name="TEST-MARKETING",
            header="",
            header_type="",
            buttons=[],
        )

        self.request = SimpleNamespace(
            name="REQ-TEST-001",
            status="RESERVED",
            whatsapp_message=None,
            meta_message_id=None,
        )

        self.message = MagicMock()
        self.message.name = "WA-MSG-0001"

        self.patches = [
            patch.object(inbox, "check_access"),
            patch.object(
                inbox, "normalize_phone",
                side_effect=lambda phone: "91" + str(phone).lstrip("+")
            ),
            patch.object(inbox, "_inbox_parse_values", side_effect=[[], []]),
            patch.object(inbox.frappe, "has_permission", return_value=True),
            patch.object(
                inbox.frappe, "get_doc",
                side_effect=[self.template, self.message]
            ),
            patch.object(inbox.frappe, "cache", self.cache),
            patch.object(
                inbox, "reserve_request",
                return_value=(self.request, True)
            ),
            patch.object(
                inbox, "_dispatch_reserved_message",
                return_value={
                    "name": "WA-MSG-0001",
                    "status": "Success",
                    "message_id": "wamid.test123",
                    "duplicate": False,
                }
            ),
        ]

        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def send(self, phone="9876543210", attach=None):
        return inbox.send_marketing_template(
            phone=phone,
            template_name="TEST-MARKETING",
            request_id=self.REQUEST_ID,
            attach=attach,
        )

    def fingerprint(self, phone=None):
        payload = {
            "phone": phone or self.PHONE,
            "template": "TEST-MARKETING",
            "body": [],
            "header": [],
            "buttons": {},
            "attach": "",
            "filename": "",
        }
        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def test_new_request_reserves_db_and_dispatches_once(self):
        result = self.send()

        self.assertEqual(result["status"], "Success")
        inbox.reserve_request.assert_called_once()
        inbox._dispatch_reserved_message.assert_called_once()

        args = inbox.reserve_request.call_args.kwargs
        self.assertEqual(args["user"], "test@example.com")
        self.assertEqual(args["request_id"], self.REQUEST_ID)
        self.assertEqual(args["payload_hash"], self.fingerprint())

        self.assertTrue(self.message.flags.inbox_deferred_send)
        self.assertEqual(
            self.message.flags.inbox_template_params["body_parameters"], []
        )

        self.cache.set.assert_not_called()
        self.cache.delete.assert_not_called()

    def test_duplicate_db_request_does_not_dispatch_again(self):
        self.request.status = "PROCESSING"
        inbox.reserve_request.return_value = (self.request, False)

        result = self.send()

        self.assertEqual(result["status"], "Processing")
        self.assertTrue(result["duplicate"])
        inbox._dispatch_reserved_message.assert_not_called()
        self.cache.set.assert_not_called()
        self.cache.delete.assert_not_called()

    def test_changed_payload_is_rejected_by_db_reservation(self):
        inbox.reserve_request.side_effect = frappe.ValidationError(
            "Request ID already used with different content"
        )

        with self.assertRaises(frappe.ValidationError):
            self.send(phone="9123456789")

        args = inbox.reserve_request.call_args.kwargs
        self.assertNotEqual(args["payload_hash"], self.fingerprint())
        inbox._dispatch_reserved_message.assert_not_called()

    def test_legacy_processing_record_blocks_new_reservation(self):
        self.cache.get.return_value = json.dumps({
            "state": "PROCESSING",
            "fingerprint": self.fingerprint(),
        })

        result = self.send()

        self.assertEqual(result["status"], "Processing")
        self.assertTrue(result["duplicate"])
        inbox.reserve_request.assert_not_called()
        inbox._dispatch_reserved_message.assert_not_called()
        self.cache.set.assert_not_called()
        self.cache.delete.assert_not_called()

    def test_invalid_legacy_record_blocks_resend(self):
        self.cache.get.return_value = "OLD-MESSAGE-NAME"

        with patch.object(
            inbox.frappe,
            "throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                self.send()

        inbox.reserve_request.assert_not_called()
        inbox._dispatch_reserved_message.assert_not_called()

    def test_invalid_template_parameters_do_not_reserve_request(self):
        self.template.template = "Hello {{1}}"

        with patch.object(
            inbox.frappe,
            "throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                self.send()

        inbox.reserve_request.assert_not_called()
        inbox._dispatch_reserved_message.assert_not_called()


    def test_valid_https_media_is_accepted(self):
        self.template.header_type = "IMAGE"
        result = self.send(attach="https://cdn.example.com/image.jpg")
        self.assertEqual(result["status"], "Success")
        inbox._dispatch_reserved_message.assert_called_once()

    def test_valid_public_file_media_is_accepted(self):
        self.template.header_type = "IMAGE"
        self.mock_db.get_value.return_value = SimpleNamespace(
            file_url="/files/public-image.jpg",
            is_private=0,
        )
        result = self.send(attach="/files/public-image.jpg")
        self.assertEqual(result["status"], "Success")
        self.mock_db.get_value.assert_called_once()
        inbox._dispatch_reserved_message.assert_called_once()

    def test_private_file_media_is_rejected(self):
        self.template.header_type = "IMAGE"
        with patch.object(
            inbox.frappe, "throw", side_effect=frappe.ValidationError
        ):
            with self.assertRaises(frappe.ValidationError):
                self.send(attach="/private/files/private-image.jpg")
        inbox.reserve_request.assert_not_called()
        inbox._dispatch_reserved_message.assert_not_called()

    def test_invalid_http_media_is_rejected(self):
        self.template.header_type = "IMAGE"
        with patch.object(
            inbox.frappe, "throw", side_effect=frappe.ValidationError
        ):
            with self.assertRaises(frappe.ValidationError):
                self.send(attach="http://example.com/image.jpg")
        inbox.reserve_request.assert_not_called()
        inbox._dispatch_reserved_message.assert_not_called()


class TestCentralInboxTextSending(unittest.TestCase):

    REQUEST_ID = "text-request-id-12345"
    PHONE = "919876543210"
    MESSAGE = "Test message"

    def setUp(self):
        frappe.local.session = SimpleNamespace(user="test@example.com")
        self.addCleanup(delattr, frappe.local, "session")

        self.request = SimpleNamespace(
            name="REQ-TEXT-001",
            status="RESERVED",
            whatsapp_message=None,
            meta_message_id=None,
        )

        self.message_doc = MagicMock()
        self.message_doc.name = "WA-TEXT-0001"

        self.patches = [
            patch.object(inbox, "_", side_effect=lambda message: message),
            patch.object(inbox, "check_access"),
            patch.object(
                inbox, "normalize_phone", return_value=self.PHONE
            ),
            patch.object(
                inbox, "reserve_request",
                return_value=(self.request, True)
            ),
            patch.object(
                inbox.frappe, "get_doc",
                return_value=self.message_doc
            ),
            patch.object(
                inbox, "_dispatch_reserved_message",
                return_value={
                    "name": "WA-TEXT-0001",
                    "status": "Success",
                    "message_id": "wamid.text001",
                    "duplicate": False,
                }
            ),
        ]

        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def send(self, message=None, request_id=None):
        return inbox.send_message(
            phone="9876543210",
            message=self.MESSAGE if message is None else message,
            request_id=request_id or self.REQUEST_ID,
        )

    def test_new_text_request_reserves_and_dispatches_once(self):
        result = self.send()

        self.assertEqual(result["status"], "Success")
        inbox.reserve_request.assert_called_once()
        inbox._dispatch_reserved_message.assert_called_once()

        args = inbox.reserve_request.call_args.kwargs
        self.assertEqual(args["user"], "test@example.com")
        self.assertEqual(args["request_id"], self.REQUEST_ID)
        self.assertEqual(args["phone"], self.PHONE)
        self.assertIsNone(args["template_name"])

        expected_payload = {
            "type": "text",
            "phone": self.PHONE,
            "message": self.MESSAGE,
        }
        canonical = json.dumps(
            expected_payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        expected_hash = hashlib.sha256(
            canonical.encode("utf-8")
        ).hexdigest()
        self.assertEqual(args["payload_hash"], expected_hash)

        self.assertTrue(self.message_doc.flags.inbox_deferred_send)
        self.assertEqual(
            self.message_doc.get_doc.call_count, 0
        )

    def test_duplicate_text_request_does_not_dispatch_again(self):
        self.request.status = "PROCESSING"
        inbox.reserve_request.return_value = (self.request, False)

        result = self.send()

        self.assertEqual(result["status"], "Processing")
        self.assertTrue(result["duplicate"])
        inbox.reserve_request.assert_called_once()
        inbox._dispatch_reserved_message.assert_not_called()
        inbox.frappe.get_doc.assert_not_called()

    def test_changed_text_payload_is_rejected_by_reservation(self):
        inbox.reserve_request.side_effect = frappe.ValidationError(
            "Request ID already used with different content"
        )

        with self.assertRaises(frappe.ValidationError):
            self.send(message="Different message")

        args = inbox.reserve_request.call_args.kwargs
        self.assertNotEqual(
            args["payload_hash"],
            hashlib.sha256(
                json.dumps(
                    {
                        "type": "text",
                        "phone": self.PHONE,
                        "message": self.MESSAGE,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
            ).hexdigest(),
        )
        inbox._dispatch_reserved_message.assert_not_called()

    def test_empty_text_message_is_rejected_before_reservation(self):
        with patch.object(
            inbox.frappe, "throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                self.send(message="   ")

        inbox.reserve_request.assert_not_called()
        inbox._dispatch_reserved_message.assert_not_called()

    def test_oversized_text_message_is_rejected_before_reservation(self):
        with patch.object(
            inbox.frappe, "throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                self.send(message="X" * 4097)

        inbox.reserve_request.assert_not_called()
        inbox._dispatch_reserved_message.assert_not_called()

    def test_invalid_request_id_is_rejected_before_reservation(self):
        with patch.object(
            inbox.frappe, "throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                self.send(request_id="bad-id")

        inbox.reserve_request.assert_not_called()
        inbox._dispatch_reserved_message.assert_not_called()


if __name__ == "__main__":
    unittest.main()
