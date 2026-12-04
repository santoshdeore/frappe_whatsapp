import frappe
from frappe.permissions import add_permission

ROLE = "WhatsApp User"

REQUIRED_PERMISSIONS = {
    "WhatsApp Message": ("read", "create"),
    "WhatsApp Templates": ("read",),
}


def setup_whatsapp_role():
    """Create the Desk role if absent; never override an existing role's settings."""
    if frappe.db.exists("Role", ROLE):
        return False

    frappe.get_doc({
        "doctype": "Role",
        "role_name": ROLE,
        "desk_access": 1,
        "disabled": 0,
    }).insert(ignore_permissions=True)

    return True


def setup_whatsapp_permissions():
    """Add required permissions without removing administrator-managed access."""
    if not frappe.db.exists("Role", ROLE):
        frappe.throw(
            f"Required role is missing: {ROLE}. "
            "Run setup_whatsapp_role before applying WhatsApp permissions."
        )

    role = frappe.get_doc("Role", ROLE)

    if role.disabled or not role.desk_access:
        frappe.logger("frappe_whatsapp.permissions").warning(
            f"Skipping WhatsApp permissions: role '{ROLE}' is "
            f"disabled={bool(role.disabled)}, "
            f"desk_access={bool(role.desk_access)}."
        )
        return False

    for doctype, required_flags in REQUIRED_PERMISSIONS.items():
        if not frappe.db.exists("DocType", doctype):
            frappe.throw(
                f"Required DocType is missing after synchronization: {doctype}"
            )

        filters = {
            "parent": doctype,
            "role": ROLE,
            "permlevel": 0,
            "if_owner": 0,
        }

        names = frappe.get_all("Custom DocPerm", filters=filters, pluck="name")

        if len(names) > 1:
            frappe.throw(
                f"Duplicate Custom DocPerm rows found for {doctype} / {ROLE}. "
                "Resolve duplicates before applying permissions."
            )

        if not names:
            # Frappe copies standard DocPerm rows before adding this role.
            add_permission(doctype, ROLE, permlevel=0, ptype="read")
            names = frappe.get_all(
                "Custom DocPerm", filters=filters, pluck="name"
            )

        if len(names) != 1:
            frappe.throw(
                f"Expected exactly one Custom DocPerm for {doctype} / {ROLE}; "
                f"found {len(names)}."
            )

        docperm = frappe.get_doc("Custom DocPerm", names[0])
        changed = False

        # Enable only required flags. Never disable any existing permission.
        for flag in required_flags:
            if not int(bool(docperm.get(flag))):
                docperm.set(flag, 1)
                changed = True

        if changed:
            docperm.save(ignore_permissions=True)


def setup_whatsapp_access():
    """Ensure the role exists and apply its required permissions."""
    setup_whatsapp_role()
    setup_whatsapp_permissions()
