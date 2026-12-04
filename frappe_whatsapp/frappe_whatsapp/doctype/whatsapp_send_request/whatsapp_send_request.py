import hashlib

import frappe
from frappe import _
from frappe.database.database import savepoint
from frappe.model.document import Document


ALLOWED_TRANSITIONS = {
    "RESERVED": {"PROCESSING", "FAILED", "UNKNOWN"},
    "PROCESSING": {"META_ACCEPTED", "FAILED", "UNKNOWN"},
    "META_ACCEPTED": {"SENT"},
    "SENT": set(),
    "FAILED": set(),
    "UNKNOWN": set(),
}


class WhatsAppSendRequest(Document):
    pass


def make_request_key(user, request_id):
    """Create a deterministic, user-scoped idempotency key."""
    raw = f"{user}:{request_id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def reserve_request(user, request_id, payload_hash, phone, template_name):
    """Atomically reserve a send request using the database unique key."""
    request_key = make_request_key(user, request_id)

    doc = frappe.get_doc({
        "doctype": "WhatsApp Send Request",
        "request_key": request_key,
        "request_id": request_id,
        "user": user,
        "payload_hash": payload_hash,
        "status": "RESERVED",
        "recipient_phone": phone,
        "template_name": template_name,
    })

    created = False

    with savepoint(catch=frappe.DuplicateEntryError):
        doc.insert(ignore_permissions=True)
        created = True

    if created:
        return doc, True

    existing_name = frappe.db.get_value(
        "WhatsApp Send Request",
        request_key,
        "name",
        for_update=True,
        cache=False,
    )
    if not existing_name:
        frappe.throw(_("Request reservation conflict. Please retry safely."))

    existing = frappe.get_doc("WhatsApp Send Request", existing_name)

    if existing.user != user or existing.payload_hash != payload_hash:
        frappe.throw(
            _("This Request ID was already used with different message content.")
        )

    return existing, False


def _get_affected_rows():
    """Return affected rows from the current database cursor."""
    cursor = getattr(frappe.db, "_cursor", None)
    if cursor is None:
        frappe.throw(_("Database cursor is unavailable."))
    return cursor.rowcount


def update_request_state(
    name,
    status,
    meta_message_id=None,
    whatsapp_message=None,
    error_details=None,
):
    """Atomically validate and persist a send-request lifecycle transition."""
    if status not in ALLOWED_TRANSITIONS:
        frappe.throw(_("Invalid WhatsApp send request state."))

    allowed_previous = [
        previous
        for previous, next_states in ALLOWED_TRANSITIONS.items()
        if status in next_states
    ]

    if not allowed_previous:
        frappe.throw(_("No valid transition is allowed to this state."))

    values = {"status": status}
    if meta_message_id is not None:
        values["meta_message_id"] = meta_message_id
    if whatsapp_message is not None:
        values["whatsapp_message"] = whatsapp_message
    if error_details is not None:
        values["error_details"] = str(error_details)[:2000]

    set_parts = []
    params = []

    for field, value in values.items():
        set_parts.append(f"`{field}` = %s")
        params.append(value)

    placeholders = ", ".join(["%s"] * len(allowed_previous))
    params.extend([name, *allowed_previous])

    frappe.db.sql(
        f"""
        UPDATE `tabWhatsApp Send Request`
        SET {", ".join(set_parts)}
        WHERE name = %s
          AND status IN ({placeholders})
        """,
        tuple(params),
    )

    affected = _get_affected_rows()

    if affected == 1:
        frappe.clear_document_cache("WhatsApp Send Request", name)
        return frappe.get_doc("WhatsApp Send Request", name)

    current = frappe.get_doc("WhatsApp Send Request", name)

    if current.status == status:
        return current

    frappe.throw(
        _("WhatsApp send request state conflict. Current state: {0}").format(
            current.status
        )
    )
