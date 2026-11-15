import unittest
from unittest.mock import MagicMock, patch

import frappe

from frappe_whatsapp.frappe_whatsapp.sidebar import (
    setup_whatsapp_sidebar_shortcuts,
)


class TestWhatsAppSidebarShortcuts(unittest.TestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        frappe.local.db = self.mock_db
        self.addCleanup(delattr, frappe.local, "db")

    def make_doc(self, existing_items=None):
        doc = MagicMock()
        doc.get.return_value = existing_items or []
        return doc

    def test_missing_page_skips_setup(self):
        with patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.db.exists",
            return_value=False,
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.get_all"
        ) as get_all, patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.logger"
        ):
            result = setup_whatsapp_sidebar_shortcuts()

        self.assertFalse(result)
        get_all.assert_not_called()

    def test_creates_shortcuts_for_crm_and_selling(self):
        crm_doc = self.make_doc()
        selling_doc = self.make_doc()

        with patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.db.exists",
            return_value=True,
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.get_all",
            side_effect=[[], []],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.get_doc",
            side_effect=[crm_doc, selling_doc],
        ) as get_doc:
            result = setup_whatsapp_sidebar_shortcuts()

        self.assertTrue(result)
        self.assertEqual(get_doc.call_count, 2)

        for doc in (crm_doc, selling_doc):
            doc.append.assert_called_once_with(
                "sidebar_items",
                {
                    "type": "Link",
                    "label": "WhatsApp Inbox",
                    "link_type": "Page",
                    "link_to": "whatsapp-inbox",
                    "icon": "message-circle",
                    "added": 1,
                    "hidden": 0,
                    "child": 0,
                },
            )
            doc.insert.assert_called_once_with(ignore_permissions=True)

    def test_preserves_existing_site_rows_and_user_sidebar(self):
        existing_row = {"type": "Link", "label": "Existing CRM Link"}
        crm_doc = self.make_doc([existing_row])
        selling_doc = self.make_doc()

        customizations = [
            [
                frappe._dict(name="crm-site", user=""),
                frappe._dict(name="crm-admin", user="Administrator"),
            ],
            [
                frappe._dict(name="selling-admin", user="Administrator"),
            ],
        ]

        with patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.db.exists",
            return_value=True,
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.get_all",
            side_effect=customizations,
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.get_doc",
            side_effect=[crm_doc, selling_doc],
        ) as get_doc:
            result = setup_whatsapp_sidebar_shortcuts()

        self.assertTrue(result)
        self.assertEqual(get_doc.call_args_list[0].args, ("Custom Sidebar", "crm-site"))
        self.assertEqual(get_doc.call_args_list[1].args[0]["module"], "Selling")

        crm_doc.append.assert_called_once()
        crm_doc.save.assert_called_once_with(ignore_permissions=True)
        crm_doc.insert.assert_not_called()

        selling_doc.append.assert_called_once()
        selling_doc.insert.assert_called_once_with(ignore_permissions=True)

    def test_existing_shortcuts_are_not_duplicated(self):
        existing_link = {
            "type": "Link",
            "link_type": "Page",
            "link_to": "whatsapp-inbox",
        }
        crm_doc = self.make_doc([existing_link])
        selling_doc = self.make_doc([existing_link])

        with patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.db.exists",
            return_value=True,
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.get_all",
            side_effect=[
                [frappe._dict(name="crm-site", user="")],
                [frappe._dict(name="selling-site", user="")],
            ],
        ), patch(
            "frappe_whatsapp.frappe_whatsapp.sidebar.frappe.get_doc",
            side_effect=[crm_doc, selling_doc],
        ):
            result = setup_whatsapp_sidebar_shortcuts()

        self.assertFalse(result)

        for doc in (crm_doc, selling_doc):
            doc.append.assert_not_called()
            doc.save.assert_not_called()
            doc.insert.assert_not_called()


if __name__ == "__main__":
    unittest.main()
