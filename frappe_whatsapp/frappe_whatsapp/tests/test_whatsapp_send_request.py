import unittest
from unittest.mock import MagicMock, patch

import frappe

from frappe_whatsapp.frappe_whatsapp.doctype.whatsapp_send_request import (
    whatsapp_send_request as send_request,
)


class TestWhatsAppSendRequest(unittest.TestCase):

    def setUp(self):
        self.db = MagicMock()
        frappe.local.db = self.db
        self.addCleanup(delattr, frappe.local, "db")

    def test_request_key_is_deterministic_and_user_scoped(self):
        key1 = send_request.make_request_key("user@example.com", "request-123")
        key2 = send_request.make_request_key("user@example.com", "request-123")
        key3 = send_request.make_request_key("other@example.com", "request-123")

        self.assertEqual(key1, key2)
        self.assertNotEqual(key1, key3)
        self.assertEqual(len(key1), 64)

    def test_new_request_is_reserved_without_commit(self):
        doc = MagicMock()

        with patch.object(send_request.frappe, "get_doc", return_value=doc):
            result, created = send_request.reserve_request(
                "user@example.com", "request-123", "hash-123",
                "919876543210", "TEST-TEMPLATE",
            )

        self.assertIs(result, doc)
        self.assertTrue(created)
        doc.insert.assert_called_once_with(ignore_permissions=True)
        self.db.commit.assert_not_called()
        self.db.savepoint.assert_called_once()
        self.db.release_savepoint.assert_called_once()

    def test_duplicate_same_payload_returns_existing_request(self):
        new_doc = MagicMock()
        existing = MagicMock()
        existing.user = "user@example.com"
        existing.payload_hash = "hash-123"
        new_doc.insert.side_effect = frappe.DuplicateEntryError("duplicate")

        with patch.object(
            send_request.frappe, "get_doc",
            side_effect=[new_doc, existing],
        ), patch.object(
            self.db, "get_value", return_value="existing-key"
        ) as get_value_mock:
            result, created = send_request.reserve_request(
                "user@example.com", "request-123", "hash-123",
                "919876543210", "TEST-TEMPLATE",
            )

        self.assertIs(result, existing)
        self.assertFalse(created)
        self.db.commit.assert_not_called()
        self.db.savepoint.assert_called_once()
        self.db.rollback.assert_called_once()
        expected_key = send_request.make_request_key(
            "user@example.com", "request-123"
        )
        get_value_mock.assert_called_once_with(
            "WhatsApp Send Request", expected_key, "name",
            for_update=True, cache=False,
        )

    def test_duplicate_request_with_changed_payload_is_rejected(self):
        new_doc = MagicMock()
        existing = MagicMock()
        existing.user = "user@example.com"
        existing.payload_hash = "original-hash"
        new_doc.insert.side_effect = frappe.DuplicateEntryError("duplicate")

        with patch.object(
            send_request.frappe, "get_doc",
            side_effect=[new_doc, existing],
        ), patch.object(
            self.db, "get_value", return_value="existing-key"
        ), patch.object(
            send_request, "_", side_effect=lambda message: message
        ), patch.object(
            send_request.frappe, "throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                send_request.reserve_request(
                    "user@example.com", "request-123", "changed-hash",
                    "919876543210", "TEST-TEMPLATE",
                )


    def test_valid_state_transitions_use_atomic_update(self):
        transitions = [
            ("PROCESSING", "RESERVED"),
            ("META_ACCEPTED", "PROCESSING"),
            ("SENT", "META_ACCEPTED"),
        ]

        for target, previous in transitions:
            with self.subTest(target=target):
                self.db._cursor.rowcount = 1
                doc = MagicMock()
                doc.status = target
                self.db.sql.reset_mock()
                self.db.commit.reset_mock()

                with patch.object(
                    send_request.frappe, "get_doc", return_value=doc
                ), patch.object(
                    send_request.frappe, "clear_document_cache"
                ):
                    result = send_request.update_request_state(
                        "request-key", target
                    )

                self.assertIs(result, doc)
                self.db.sql.assert_called_once()
                query, params = self.db.sql.call_args.args
                self.assertIn("WHERE name = %s", query)
                self.assertIn("status IN (%s)", query)
                self.assertEqual(params, (target, "request-key", previous))
                self.db.commit.assert_not_called()

    def test_repeated_target_state_is_idempotent(self):
        self.db._cursor.rowcount = 0
        current = MagicMock()
        current.status = "PROCESSING"

        with patch.object(
            send_request.frappe, "get_doc", return_value=current
        ):
            result = send_request.update_request_state(
                "request-key", "PROCESSING"
            )

        self.assertIs(result, current)
        self.db.commit.assert_not_called()

    def test_concurrent_transition_conflict_is_rejected(self):
        self.db._cursor.rowcount = 0
        current = MagicMock()
        current.status = "SENT"

        with patch.object(
            send_request.frappe, "get_doc", return_value=current
        ), patch.object(
            send_request, "_", side_effect=lambda message: message
        ), patch.object(
            send_request.frappe,
            "throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                send_request.update_request_state(
                    "request-key", "PROCESSING"
                )

        self.db.commit.assert_not_called()

    def test_unknown_target_state_is_rejected(self):
        with patch.object(
            send_request, "_", side_effect=lambda message: message
        ), patch.object(
            send_request.frappe,
            "throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                send_request.update_request_state(
                    "request-key", "NOT_A_REAL_STATE"
                )

        self.db.sql.assert_not_called()
        self.db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
