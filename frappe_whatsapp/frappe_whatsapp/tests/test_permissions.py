import unittest
from unittest.mock import MagicMock, patch

import frappe

from frappe_whatsapp.frappe_whatsapp.permissions import (
    ROLE,
    setup_whatsapp_role,
    setup_whatsapp_permissions,
    setup_whatsapp_access,
)


class TestWhatsAppPermissions(unittest.TestCase):

    def setUp(self):
        # Bind a mock DB to Frappe's LocalProxy without initializing a Site.
        self.mock_db = MagicMock()
        frappe.local.db = self.mock_db
        self.addCleanup(delattr, frappe.local, "db")

    def test_create_role_when_missing(self):
        with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists", return_value=False), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc") as get_doc:

            role_doc = MagicMock()
            get_doc.return_value = role_doc

            result = setup_whatsapp_role()

            self.assertTrue(result)
            get_doc.assert_called_once()
            role_doc.insert.assert_called_once_with(ignore_permissions=True)

            role_data = get_doc.call_args.args[0]
            self.assertEqual(role_data["doctype"], "Role")
            self.assertEqual(role_data["role_name"], ROLE)
            self.assertEqual(role_data["desk_access"], 1)
            self.assertEqual(role_data["disabled"], 0)

    def test_existing_role_is_not_modified(self):
        with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists", return_value=True), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc") as get_doc:

            result = setup_whatsapp_role()

            self.assertFalse(result)
            get_doc.assert_not_called()

    def test_disabled_role_skips_permissions(self):
        role = MagicMock()
        role.disabled = 1
        role.desk_access = 1

        with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists", return_value=True), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc", return_value=role), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_all") as get_all, \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.add_permission") as add_permission:

            with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.logger"):
                result = setup_whatsapp_permissions()

            self.assertFalse(result)
            get_all.assert_not_called()
            add_permission.assert_not_called()

    def test_role_without_desk_access_skips_permissions(self):
        role = MagicMock()
        role.disabled = 0
        role.desk_access = 0

        with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists", return_value=True), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc", return_value=role), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_all") as get_all:

            with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.logger"):
                result = setup_whatsapp_permissions()

            self.assertFalse(result)
            get_all.assert_not_called()

    def test_missing_role_raises_error(self):
        with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists", return_value=False):
            with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.throw", side_effect=frappe.ValidationError):
                with self.assertRaises(frappe.ValidationError):
                    setup_whatsapp_permissions()

    def test_missing_doctype_raises_error(self):
        role = MagicMock()
        role.disabled = 0
        role.desk_access = 1

        with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists",
                   side_effect=[True, False]), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc", return_value=role):

            with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.throw", side_effect=frappe.ValidationError):
                with self.assertRaises(frappe.ValidationError):
                    setup_whatsapp_permissions()

    def test_duplicate_custom_permissions_raise_error(self):
        role = MagicMock()
        role.disabled = 0
        role.desk_access = 1

        with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists", return_value=True), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc", return_value=role), \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_all",
                   return_value=["perm-1", "perm-2"]):

            with patch("frappe_whatsapp.frappe_whatsapp.permissions.frappe.throw", side_effect=frappe.ValidationError):
                with self.assertRaises(frappe.ValidationError):
                    setup_whatsapp_permissions()

    def test_access_setup_calls_role_and_permissions(self):
        with patch("frappe_whatsapp.frappe_whatsapp.permissions.setup_whatsapp_role") as role_setup, \
             patch("frappe_whatsapp.frappe_whatsapp.permissions.setup_whatsapp_permissions") as permission_setup:

            setup_whatsapp_access()

            role_setup.assert_called_once_with()
            permission_setup.assert_called_once_with()

    def test_existing_extra_permissions_are_preserved(self):
        role = MagicMock()
        role.disabled = 0
        role.desk_access = 1

        message_perm = MagicMock()
        template_perm = MagicMock()

        # Existing permissions are deliberately enabled, including extra flags.
        message_perm.get.return_value = 1
        template_perm.get.return_value = 1

        with patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists",
            side_effect=[True, True, True],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc",
            side_effect=[role, message_perm, template_perm],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_all",
            side_effect=[["message-perm"], ["template-perm"]],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.add_permission"
        ) as add_permission:
            setup_whatsapp_permissions()

        add_permission.assert_not_called()
        message_perm.set.assert_not_called()
        template_perm.set.assert_not_called()
        message_perm.save.assert_not_called()
        template_perm.save.assert_not_called()

    def test_missing_required_permissions_are_added_without_revoking_others(self):
        role = MagicMock()
        role.disabled = 0
        role.desk_access = 1

        message_perm = MagicMock()
        template_perm = MagicMock()

        # Message has read + export; create is missing.
        message_perm.get.side_effect = lambda field: (
            1 if field in ("read", "export") else 0
        )

        # Template has export; read is missing.
        template_perm.get.side_effect = lambda field: (
            1 if field == "export" else 0
        )

        with patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists",
            side_effect=[True, True, True],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc",
            side_effect=[role, message_perm, template_perm],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_all",
            side_effect=[["message-perm"], ["template-perm"]],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.add_permission"
        ) as add_permission:
            setup_whatsapp_permissions()

        add_permission.assert_not_called()
        message_perm.set.assert_called_once_with("create", 1)
        template_perm.set.assert_called_once_with("read", 1)
        message_perm.save.assert_called_once_with(ignore_permissions=True)
        template_perm.save.assert_called_once_with(ignore_permissions=True)

    def test_missing_custom_permission_rows_are_created(self):
        role = MagicMock()
        role.disabled = 0
        role.desk_access = 1

        message_perm = MagicMock()
        template_perm = MagicMock()

        # add_permission creates a row with read enabled.
        message_perm.get.side_effect = lambda field: (
            1 if field == "read" else 0
        )
        template_perm.get.side_effect = lambda field: (
            1 if field == "read" else 0
        )

        with patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists",
            side_effect=[True, True, True],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc",
            side_effect=[role, message_perm, template_perm],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_all",
            side_effect=[[], ["message-perm"], [], ["template-perm"]],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.add_permission"
        ) as add_permission:
            setup_whatsapp_permissions()

        self.assertEqual(add_permission.call_count, 2)
        add_permission.assert_any_call(
            "WhatsApp Message", ROLE, permlevel=0, ptype="read"
        )
        add_permission.assert_any_call(
            "WhatsApp Templates", ROLE, permlevel=0, ptype="read"
        )

        message_perm.set.assert_called_once_with("create", 1)
        template_perm.set.assert_not_called()
        message_perm.save.assert_called_once_with(ignore_permissions=True)
        template_perm.save.assert_not_called()

    def test_existing_permissions_are_not_duplicated(self):
        role = MagicMock()
        role.disabled = 0
        role.desk_access = 1

        message_perm = MagicMock()
        template_perm = MagicMock()

        expected = {
            "read": 1,
            "create": 1,
            "write": 0,
            "delete": 0,
            "submit": 0,
            "cancel": 0,
            "amend": 0,
            "mask": 0,
            "report": 0,
            "export": 0,
            "import": 0,
            "share": 0,
            "print": 0,
            "email": 0,
            "select": 0,
        }

        message_perm.get.side_effect = lambda field: expected.get(field, 0)
        template_perm.get.side_effect = lambda field: (
            1 if field == "read" else 0
        )

        with patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.db.exists",
            side_effect=[True, True, True],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_doc",
            side_effect=[role, message_perm, template_perm],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.frappe.get_all",
            side_effect=[["message-perm"], ["template-perm"]],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.permissions.add_permission"
        ) as add_permission:

            setup_whatsapp_permissions()

        add_permission.assert_not_called()
        message_perm.save.assert_not_called()
        template_perm.save.assert_not_called()
