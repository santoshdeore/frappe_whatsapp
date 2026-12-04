import unittest
from unittest.mock import MagicMock, call, patch

import frappe

from frappe_whatsapp.frappe_whatsapp.api import central_inbox as inbox


class TestCentralInboxRecovery(unittest.TestCase):

    def setUp(self):
        self.db = MagicMock()
        frappe.local.db = self.db
        self.addCleanup(delattr, frappe.local, "db")

        self.request = MagicMock()
        self.request.status = "PROCESSING"
        self.request.whatsapp_message = None
        self.request.meta_message_id = None

        self.doc = MagicMock()
        self.doc.name = "WA-MSG-TEST-001"
        self.doc.message_id = "wamid.test-001"

    @patch.object(inbox.frappe, "get_doc")
    @patch.object(inbox, "update_request_state")
    def test_successful_recovery(self, update_state, get_doc):
        get_doc.return_value = self.request
        update_state.side_effect = [
            MagicMock(status="META_ACCEPTED"),
            MagicMock(status="SENT"),
        ]

        result = inbox._persist_meta_accepted_message(
            "request-001", self.doc
        )

        self.assertEqual(result.status, "SENT")
        self.assertEqual(update_state.call_args_list, [
            call(
                "request-001",
                "META_ACCEPTED",
                meta_message_id="wamid.test-001",
                whatsapp_message="WA-MSG-TEST-001",
            ),
            call("request-001", "SENT"),
        ])
        self.assertEqual(self.db.commit.call_count, 2)

    @patch.object(inbox.frappe, "get_doc")
    @patch.object(inbox, "update_request_state")
    def test_first_database_attempt_fails_second_succeeds(
        self, update_state, get_doc
    ):
        get_doc.return_value = self.request
        update_state.side_effect = [
            RuntimeError("Temporary DB failure"),
            MagicMock(status="META_ACCEPTED"),
            MagicMock(status="SENT"),
        ]

        result = inbox._persist_meta_accepted_message(
            "request-001", self.doc
        )

        self.assertEqual(result.status, "SENT")
        self.db.rollback.assert_called_once()
        self.assertEqual(update_state.call_count, 3)

    @patch.object(inbox.frappe, "get_doc")
    @patch.object(inbox, "update_request_state")
    def test_both_database_attempts_fail_without_resend(
        self, update_state, get_doc
    ):
        get_doc.return_value = self.request
        update_state.side_effect = RuntimeError("Database unavailable")

        result = inbox._persist_meta_accepted_message(
            "request-001", self.doc
        )

        self.assertIs(result, self.request)
        self.assertEqual(update_state.call_count, 2)
        self.db.rollback.assert_called()
        self.db.log_error if hasattr(self.db, "log_error") else None

    @patch.object(inbox.frappe, "get_doc")
    @patch.object(inbox, "update_request_state")
    def test_message_reference_mismatch_is_rejected(
        self, update_state, get_doc
    ):
        self.request.whatsapp_message = "WA-MSG-OTHER"
        get_doc.return_value = self.request

        with patch.object(
            inbox.frappe,
            "log_error",
        ):
            result = inbox._persist_meta_accepted_message(
                "request-001", self.doc
            )

        self.assertIs(result, self.request)
        update_state.assert_not_called()
        self.doc.db_set.assert_not_called()


    @patch.object(inbox, "update_request_state")
    @patch.object(inbox.frappe, "get_doc")
    def test_dispatch_failure_persists_failed_state(
        self, get_doc, update_state
    ):
        self.request.status = "PROCESSING"
        get_doc.return_value = self.request
        update_state.return_value = MagicMock(status="FAILED")

        result = inbox._persist_dispatch_failure(
            "request-001", self.doc, "FAILED",
            RuntimeError("Meta rejected request")
        )

        self.assertEqual(result.status, "FAILED")
        self.doc.db_set.assert_called_once_with(
            {"status": "Failed", "message_id": "wamid.test-001"},
            update_modified=False,
        )
        update_state.assert_called_once_with(
            "request-001",
            "FAILED",
            whatsapp_message="WA-MSG-TEST-001",
            error_details="Meta rejected request",
        )
        self.doc.send_outgoing.assert_not_called()
        self.db.commit.assert_called_once()

    @patch.object(inbox, "update_request_state")
    @patch.object(inbox.frappe, "get_doc")
    def test_dispatch_failure_persists_unknown_state(
        self, get_doc, update_state
    ):
        self.request.status = "PROCESSING"
        get_doc.return_value = self.request
        update_state.return_value = MagicMock(status="UNKNOWN")

        result = inbox._persist_dispatch_failure(
            "request-001", self.doc, "UNKNOWN",
            RuntimeError("Network timeout")
        )

        self.assertEqual(result.status, "UNKNOWN")
        self.doc.db_set.assert_called_once_with(
            {"status": "Unknown", "message_id": "wamid.test-001"},
            update_modified=False,
        )
        self.doc.send_outgoing.assert_not_called()

    @patch.object(inbox, "update_request_state")
    @patch.object(inbox.frappe, "get_doc")
    def test_dispatch_failure_retries_database_once(
        self, get_doc, update_state
    ):
        self.request.status = "PROCESSING"
        get_doc.return_value = self.request
        update_state.side_effect = [
            RuntimeError("Temporary DB failure"),
            MagicMock(status="FAILED"),
        ]

        result = inbox._persist_dispatch_failure(
            "request-001", self.doc, "FAILED",
            RuntimeError("Meta rejected request")
        )

        self.assertEqual(result.status, "FAILED")
        self.assertEqual(update_state.call_count, 2)
        self.db.rollback.assert_called_once()
        self.db.commit.assert_called_once()
        self.doc.send_outgoing.assert_not_called()

    @patch.object(inbox, "update_request_state")
    @patch.object(inbox.frappe, "get_doc")
    def test_dispatch_failure_both_attempts_fail(
        self, get_doc, update_state
    ):
        self.request.status = "PROCESSING"
        get_doc.return_value = self.request
        update_state.side_effect = RuntimeError("Database unavailable")

        with patch.object(inbox.frappe, "log_error") as log_error:
            result = inbox._persist_dispatch_failure(
                "request-001", self.doc, "FAILED",
                RuntimeError("Meta rejected request")
            )

        self.assertIs(result, self.request)
        self.assertEqual(update_state.call_count, 2)
        self.assertEqual(self.doc.db_set.call_count, 2)
        self.db.rollback.assert_called()
        log_error.assert_called_once()
        self.doc.send_outgoing.assert_not_called()


    @patch.object(inbox, "_request_response")
    @patch.object(inbox, "_persist_dispatch_failure")
    @patch.object(inbox, "update_request_state")
    def test_dispatch_without_meta_acceptance_uses_unknown_recovery(
        self, update_state, persist_failure, request_response
    ):
        request = MagicMock()
        request.name = "request-001"
        doc = MagicMock()
        doc.name = "WA-MSG-TEST-002"
        doc.message_id = None
        doc.flags.get.return_value = None

        recovered_request = MagicMock(status="UNKNOWN")
        persist_failure.return_value = recovered_request
        request_response.return_value = {"status": "Unknown"}

        result = inbox._dispatch_reserved_message(request, doc)

        persist_failure.assert_called_once()
        args, kwargs = persist_failure.call_args
        self.assertEqual(args[0], "request-001")
        self.assertIs(args[1], doc)
        self.assertEqual(args[2], "UNKNOWN")
        self.assertIn("Meta acceptance could not be confirmed", str(args[3]))
        request_response.assert_called_once_with(recovered_request)
        self.assertEqual(result, {"status": "Unknown"})
        doc.send_outgoing.assert_called_once_with()
        self.assertEqual(update_state.call_count, 1)

    @patch.object(inbox, "_request_response")
    @patch.object(inbox, "_persist_dispatch_failure", return_value=None)
    @patch.object(inbox, "update_request_state")
    def test_dispatch_unknown_recovery_failure_returns_unknown_without_resend(
        self, update_state, persist_failure, request_response
    ):
        request = MagicMock()
        request.name = "request-002"
        doc = MagicMock()
        doc.name = "WA-MSG-TEST-003"
        doc.message_id = None
        doc.flags.get.return_value = None

        result = inbox._dispatch_reserved_message(request, doc)

        persist_failure.assert_called_once()
        request_response.assert_not_called()
        self.assertEqual(result, {
            "name": "WA-MSG-TEST-003",
            "status": "Unknown",
            "message_id": None,
            "duplicate": False,
        })
        doc.send_outgoing.assert_called_once_with()
        self.assertEqual(update_state.call_count, 1)


if __name__ == "__main__":
    unittest.main()
