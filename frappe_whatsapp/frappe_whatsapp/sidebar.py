import frappe


def setup_whatsapp_sidebar_shortcuts():
    """Add WhatsApp Inbox to the site-level CRM and Selling sidebars only."""
    if not frappe.db.exists("Page", "whatsapp-inbox"):
        frappe.logger("frappe_whatsapp.sidebar").warning(
            "Skipping sidebar setup: Page 'whatsapp-inbox' is missing."
        )
        return False

    changed = False

    for module in ("CRM", "Selling"):
        if not frappe.db.exists("Module Def", module):
            frappe.logger("frappe_whatsapp.sidebar").warning(
                f"Skipping sidebar setup: module '{module}' is missing."
            )
            continue

        customizations = frappe.get_all(
            "Custom Sidebar",
            filters={"module": module},
            fields=["name", "user"],
        )

        site_layer = next(
            (row for row in customizations if not row.get("user")),
            None,
        )

        if site_layer:
            doc = frappe.get_doc("Custom Sidebar", site_layer.name)
        else:
            doc = frappe.get_doc({
                "doctype": "Custom Sidebar",
                "module": module,
            })

        items = doc.get("sidebar_items") or []
        exists = any(
            row.get("type") == "Link"
            and row.get("link_type") == "Page"
            and row.get("link_to") == "whatsapp-inbox"
            for row in items
        )

        if exists:
            continue

        doc.append("sidebar_items", {
            "type": "Link",
            "label": "WhatsApp Inbox",
            "link_type": "Page",
            "link_to": "whatsapp-inbox",
            "icon": "message-circle",
            "added": 1,
            "hidden": 0,
            "child": 0,
        })

        if site_layer:
            doc.save(ignore_permissions=True)
        else:
            doc.insert(ignore_permissions=True)

        changed = True

    return changed
