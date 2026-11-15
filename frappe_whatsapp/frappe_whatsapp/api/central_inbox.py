import hashlib
import json
import re
import frappe
from frappe import _
from frappe_whatsapp.frappe_whatsapp.doctype.whatsapp_send_request.whatsapp_send_request import (
    reserve_request,
    update_request_state,
)


def check_access(permission="read"):
    if frappe.session.user == "Guest":
        frappe.throw(_("Login required"), frappe.PermissionError)

    allowed_roles = {"WhatsApp User", "System Manager"}
    if not allowed_roles.intersection(frappe.get_roles()):
        frappe.throw(_("You do not have access to WhatsApp Inbox"), frappe.PermissionError)

    if not frappe.has_permission("WhatsApp Message", ptype=permission):
        frappe.throw(_("You do not have permission to access WhatsApp Messages"), frappe.PermissionError)


def get_contact_number(message):
    return (message.get("from") if message.get("type") == "Incoming"
            else message.get("to")) or ""


def normalize_phone(phone):
    phone = str(phone or "").strip()

    if phone.startswith("+"):
        phone = phone[1:]

    phone = re.sub(r"[\s().-]", "", phone)

    if not phone.isdigit() or not 8 <= len(phone) <= 15:
        frappe.throw(_("Enter a valid international phone number (8-15 digits)"))

    return phone


@frappe.whitelist()
def get_conversations(search=None):
    check_access("read")

    rows = frappe.get_list(
        "WhatsApp Message",
        fields=[
            "name", "type", "to", "from", "message", "status",
            "creation", "profile_name", "content_type"
        ],
        order_by="creation desc",
        page_length=1000
    )

    conversations = {}
    for row in rows:
        phone = get_contact_number(row)
        if not phone:
            continue

        if phone not in conversations:
            conversations[phone] = {
                "phone": phone,
                "profile_name": row.get("profile_name") or phone,
                "last_message": row.get("message") or "",
                "last_message_type": row.get("content_type") or "text",
                "last_message_time": row.get("creation"),
                "last_status": row.get("status"),
                "last_direction": row.get("type"),
            }

    result = list(conversations.values())

    if search:
        term = str(search).strip().lower()
        result = [
            c for c in result
            if term in c["phone"].lower()
            or term in c["profile_name"].lower()
            or term in c["last_message"].lower()
        ]

    return result


@frappe.whitelist()
def get_messages(phone, limit=200):
    check_access("read")

    phone = normalize_phone(phone)

    try:
        limit = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        limit = 200

    rows = frappe.get_list(
        "WhatsApp Message",
        fields=[
            "name", "type", "to", "from", "message", "status",
            "creation", "profile_name", "content_type",
            "message_id", "reply_to_message_id",
            "template", "message_type", "attach"
        ],
        or_filters=[
            {"from": phone},
            {"to": phone}
        ],
        order_by="creation desc",
        page_length=limit
    )

    rows.reverse()

    if frappe.has_permission('WhatsApp Templates', ptype='read'):
        template_cache = {}

        for row in rows:
            if row.get("message_type") != "Template" or not row.get("template"):
                continue

            template_name = row.get("template")

            if template_name not in template_cache:
                if frappe.db.exists("WhatsApp Templates", template_name):
                    template = frappe.get_cached_doc(
                        "WhatsApp Templates", template_name
                    )

                    template_cache[template_name] = {
                        "name": template.template_name or template.actual_name,
                        "body": template.template or "",
                        "footer": template.footer or "",
                        "header_type": template.header_type or "",
                        "sample": template.sample or "",
                        "buttons": [
                            {
                                "label": button.button_label or "",
                                "type": button.button_type or "",
                            }
                            for button in (template.buttons or [])
                        ],
                    }
                else:
                    template_cache[template_name] = None

            row["template_display"] = template_cache[template_name]


    return rows


def _validate_send_request_id(request_id):
    request_id = str(request_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{16,64}", request_id):
        frappe.throw(_("Invalid send request ID"))
    return request_id


def _request_response(request, duplicate=False):
    state = request.status

    response_status = {
        "RESERVED": "Processing",
        "PROCESSING": "Processing",
        "META_ACCEPTED": "Processing",
        "SENT": "Success",
        "FAILED": "Failed",
        "UNKNOWN": "Unknown",
    }.get(state, "Processing")

    result = {
        "status": response_status,
        "duplicate": bool(duplicate),
    }

    if request.whatsapp_message:
        message = frappe.get_doc(
            "WhatsApp Message", request.whatsapp_message
        )
        result.update({
            "name": message.name,
            "message_id": message.message_id,
        })

    return result


def _legacy_marketing_request_response(user, request_id, fingerprint):
    """Read old Redis idempotency records without creating or modifying them."""
    cache_key = frappe.cache.make_key(
        "sproflow:wa-inbox:marketing:{0}:{1}".format(user, request_id)
    )

    try:
        value = frappe.cache.get(cache_key)
    except Exception:
        frappe.throw(
            _("Unable to verify an earlier Marketing request. Do not resend yet.")
        )

    if not value:
        return None

    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            value = None

    try:
        state = json.loads(value) if value else None
    except (TypeError, ValueError):
        state = None

    if not isinstance(state, dict):
        frappe.throw(
            _("An earlier request with this ID exists. Generate a new Request ID.")
        )

    state_name = state.get("state")

    if state_name not in ("PROCESSING", "COMPLETE"):
        frappe.throw(
            _("This earlier send request has an unknown state. Do not resend it.")
        )

    if state.get("fingerprint") != fingerprint:
        frappe.throw(
            _("This Request ID was already used with different message content.")
        )

    if state_name == "PROCESSING":
        return {"status": "Processing", "duplicate": True}

    message_name = state.get("name")
    if not message_name:
        frappe.throw(
            _("The earlier completed request has no Message reference. Do not resend it.")
        )

    try:
        existing = frappe.get_doc("WhatsApp Message", message_name)
    except Exception:
        frappe.throw(
            _("The earlier Message could not be verified. Do not resend it.")
        )

    return {
        "name": existing.name,
        "status": existing.status,
        "message_id": existing.message_id,
        "duplicate": True,
    }


def _persist_meta_accepted_message(request_name, doc):
    """Persist an accepted Meta message without ever dispatching it again."""
    last_error = None

    for attempt in range(2):
        try:
            current = frappe.get_doc(
                "WhatsApp Send Request", request_name
            )

            if (
                current.whatsapp_message
                and current.whatsapp_message != doc.name
            ):
                frappe.throw(
                    _("Stored WhatsApp Message reference does not match.")
                )

            if (
                current.meta_message_id
                and current.meta_message_id != doc.message_id
            ):
                frappe.throw(
                    _("Stored Meta message ID does not match.")
                )

            if current.status == "SENT":
                return current

            if current.status not in ("PROCESSING", "META_ACCEPTED"):
                frappe.throw(
                    _("Cannot recover request in state {0}.").format(
                        current.status
                    )
                )

            # Persist the WhatsApp Message record first.
            doc.db_set(
                {
                    "status": "Success",
                    "message_id": doc.message_id,
                },
                update_modified=False,
            )

            if current.status == "PROCESSING":
                update_request_state(
                    request_name,
                    "META_ACCEPTED",
                    meta_message_id=doc.message_id,
                    whatsapp_message=doc.name,
                )
            else:
                frappe.db.set_value(
                    "WhatsApp Send Request",
                    request_name,
                    {
                        "meta_message_id": doc.message_id,
                        "whatsapp_message": doc.name,
                    },
                    update_modified=False,
                )
                frappe.clear_document_cache(
                    "WhatsApp Send Request", request_name
                )

            # Commit Message + META_ACCEPTED together.
            frappe.db.commit()

            # SENT is a separate, valid lifecycle transition.
            current = update_request_state(request_name, "SENT")
            frappe.db.commit()
            return current

        except Exception as exc:
            frappe.db.rollback()
            last_error = exc

    # Never retry the Meta API call. Only report the persisted DB state.
    try:
        frappe.log_error(
            message=(
                f"Meta accepted message {doc.message_id}, but database "
                f"recovery failed after two attempts. "
                f"Request: {request_name}. Error: {last_error}"
            ),
            title="WhatsApp Inbox Persistence Recovery Failed",
        )
    except Exception:
        pass

    try:
        return frappe.get_doc("WhatsApp Send Request", request_name)
    except Exception:
        return None



def _persist_dispatch_failure(request_name, doc, outcome, exc):
    """Persist a failed or ambiguous dispatch without resending to Meta."""
    if outcome not in ("FAILED", "UNKNOWN"):
        outcome = "UNKNOWN"

    message_status = "Failed" if outcome == "FAILED" else "Unknown"
    last_error = None

    for attempt in range(2):
        try:
            current = frappe.get_doc(
                "WhatsApp Send Request", request_name
            )

            if (
                current.whatsapp_message
                and current.whatsapp_message != doc.name
            ):
                frappe.throw(
                    _("Stored WhatsApp Message reference does not match.")
                )

            if current.status == outcome:
                return current

            if current.status != "PROCESSING":
                frappe.throw(
                    _("Cannot persist dispatch outcome for request in state {0}.").format(
                        current.status
                    )
                )

            doc.db_set(
                {
                    "status": message_status,
                    "message_id": doc.message_id,
                },
                update_modified=False,
            )

            current = update_request_state(
                request_name,
                outcome,
                whatsapp_message=doc.name,
                error_details=str(exc),
            )

            frappe.db.commit()
            return current

        except Exception as recovery_exc:
            frappe.db.rollback()
            last_error = recovery_exc

    try:
        frappe.log_error(
            message=(
                f"Dispatch outcome {outcome} could not be persisted after "
                f"two attempts. Request: {request_name}. "
                f"Original error: {exc}. Recovery error: {last_error}"
            ),
            title="WhatsApp Inbox Dispatch Recovery Failed",
        )
    except Exception:
        pass

    try:
        return frappe.get_doc("WhatsApp Send Request", request_name)
    except Exception:
        return None


def _dispatch_reserved_message(request, doc):
    """Persist the message and reservation before making the Meta API call."""

    try:
        doc.insert()

        update_request_state(
            request.name,
            "PROCESSING",
            whatsapp_message=doc.name,
        )

        # Critical boundary: both records must be committed before Meta.
        frappe.db.commit()

    except Exception:
        frappe.db.rollback()
        raise

    try:
        # Exactly one dispatch attempt for this reserved request.
        doc.send_outgoing()

    except Exception as exc:
        outcome = doc.flags.get("inbox_send_outcome")

        # If dispatch outcome cannot be established, never retry automatically.
        if outcome not in ("FAILED", "UNKNOWN"):
            outcome = "UNKNOWN"

        message_status = "Failed" if outcome == "FAILED" else "Unknown"

        request = _persist_dispatch_failure(
            request.name, doc, outcome, exc
        )

        if request:
            return _request_response(request)

        return {
            "name": doc.name,
            "status": "Unknown",
            "message_id": doc.message_id,
            "duplicate": False,
        }

    outcome = doc.flags.get("inbox_send_outcome")

    if outcome != "META_ACCEPTED" or not doc.message_id:
        recovery_error = RuntimeError(
            "Meta acceptance could not be confirmed."
        )

        request = _persist_dispatch_failure(
            request.name,
            doc,
            "UNKNOWN",
            recovery_error,
        )

        if request:
            return _request_response(request)

        return {
            "name": doc.name,
            "status": "Unknown",
            "message_id": doc.message_id,
            "duplicate": False,
        }

    # Meta has accepted the message. Recovery is DB-only; never resend.
    request = _persist_meta_accepted_message(request.name, doc)

    if request:
        return _request_response(request)

    return {
        "name": doc.name,
        "status": "Unknown",
        "message_id": doc.message_id,
        "duplicate": False,
    }


@frappe.whitelist()
def send_message(phone, message, request_id=None):
    check_access("create")

    request_id = _validate_send_request_id(request_id)
    phone = normalize_phone(phone)
    message = str(message or "").strip()

    if not message:
        frappe.throw(_("Message cannot be empty"))

    if len(message) > 4096:
        frappe.throw(_("Message cannot exceed 4096 characters"))

    request_payload = {
        "type": "text",
        "phone": phone,
        "message": message,
    }

    canonical_payload = json.dumps(
        request_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    payload_hash = hashlib.sha256(
        canonical_payload.encode("utf-8")
    ).hexdigest()

    request, created = reserve_request(
        user=frappe.session.user,
        request_id=request_id,
        payload_hash=payload_hash,
        phone=phone,
        template_name=None,
    )

    if not created:
        return _request_response(request, duplicate=True)

    doc = frappe.get_doc({
        "doctype": "WhatsApp Message",
        "type": "Outgoing",
        "to": phone,
        "message": message,
        "message_type": "Manual",
        "content_type": "text",
    })

    doc.flags.inbox_deferred_send = True

    return _dispatch_reserved_message(request, doc)


def _template_variables(text):
    """Return ordered numeric WhatsApp template placeholders."""
    indexes = sorted({
        int(value)
        for value in re.findall(r"{{\s*(\d+)\s*}}", text or "")
    })
    if indexes and indexes != list(range(1, max(indexes) + 1)):
        frappe.throw(_("Template variables must be sequential, starting at {{1}}"))
    return indexes


@frappe.whitelist()
def get_marketing_templates():
    """List only approved marketing templates visible to the current user."""
    check_access("read")

    if not frappe.has_permission("WhatsApp Templates", ptype="read"):
        frappe.throw(_("You do not have permission to read WhatsApp Templates"),
                     frappe.PermissionError)

    return frappe.get_list(
        "WhatsApp Templates",
        filters={"category": "MARKETING", "status": "APPROVED"},
        fields=[
            "name", "template_name", "actual_name",
            "language", "language_code", "header_type",
        ],
        order_by="template_name asc",
        page_length=500,
    )


@frappe.whitelist()
def get_marketing_template_details(template_name):
    """Return safe preview metadata and runtime variable requirements."""
    check_access("read")

    if not frappe.has_permission("WhatsApp Templates", ptype="read"):
        frappe.throw(_("You do not have permission to read WhatsApp Templates"),
                     frappe.PermissionError)

    template_name = str(template_name or "").strip()
    if not template_name:
        frappe.throw(_("Select a Marketing Template"))

    if not frappe.db.exists("WhatsApp Templates", template_name):
        frappe.throw(_("Marketing Template not found"))

    template = frappe.get_doc("WhatsApp Templates", template_name)

    if template.category != "MARKETING" or template.status != "APPROVED":
        frappe.throw(_("Only APPROVED MARKETING templates can be used in Inbox"))

    buttons = []
    for button in template.buttons or []:
        buttons.append({
            "type": button.button_type or "",
            "label": button.button_label or "",
            "url_type": button.url_type or "",
            "website_url": button.website_url or "",
            "example_url": button.example_url or "",
        })

    return {
        "name": template.name,
        "template_name": template.template_name or "",
        "actual_name": template.actual_name or template.template_name or "",
        "language": template.language or "",
        "language_code": template.language_code or "",
        "category": template.category,
        "status": template.status,
        "body": template.template or "",
        "body_variables": _template_variables(template.template or ""),
        "footer": template.footer or "",
        "header_type": template.header_type or "",
        "header": template.header or "",
        "header_variables": _template_variables(template.header or "")
            if template.header_type == "TEXT" else [],
        "sample": template.sample or "",
        "buttons": buttons,
    }


def _inbox_parse_values(value, label):
    """Normalize a list of template parameter values."""
    if value in (None, ""):
        return []
    if isinstance(value, str):
        try:
            value = frappe.parse_json(value)
        except Exception:
            frappe.throw(_("{0} must be a JSON array").format(label))
    if not isinstance(value, list):
        frappe.throw(_("{0} must be a list").format(label))
    values = []
    for item in value:
        if item is None:
            frappe.throw(_("{0} cannot contain empty values").format(label))
        item = str(item).strip()
        if not item or len(item) > 1024:
            frappe.throw(_("{0} contains an empty or oversized value").format(label))
        values.append(item)
    return values


@frappe.whitelist()
def send_marketing_template(phone, template_name, body_parameters=None,
                            header_parameters=None, dynamic_button_parameters=None,
                            attach=None, filename=None, request_id=None):
    """Send an approved marketing template from Central Inbox."""
    check_access("create")

    request_id = str(request_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{16,64}", request_id):
        frappe.throw(_("Invalid send request ID"))

    if not frappe.has_permission("WhatsApp Templates", ptype="read"):
        frappe.throw(_("You do not have permission to read WhatsApp Templates"),
                     frappe.PermissionError)

    phone = normalize_phone(phone)
    template_name = str(template_name or "").strip()
    if not template_name or not frappe.db.exists("WhatsApp Templates", template_name):
        frappe.throw(_("Marketing Template not found"))

    template = frappe.get_doc("WhatsApp Templates", template_name)
    if template.category != "MARKETING" or template.status != "APPROVED":
        frappe.throw(_("Only APPROVED MARKETING templates can be sent from Inbox"))

    body_values = _inbox_parse_values(body_parameters, _("Body parameters"))
    header_values = _inbox_parse_values(header_parameters, _("Header parameters"))

    def variable_count(value):
        indexes = sorted({int(x) for x in re.findall(r"{{\s*(\d+)\s*}}", value or "")})
        if indexes and indexes != list(range(1, max(indexes) + 1)):
            frappe.throw(_("Template variables must be sequential, starting at {{1}}"))
        return len(indexes)

    expected_body = variable_count(template.template or "")
    expected_header = variable_count(template.header or "") if template.header_type == "TEXT" else 0
    if len(body_values) != expected_body:
        frappe.throw(_("Body requires exactly {0} parameter(s)").format(expected_body))
    if len(header_values) != expected_header:
        frappe.throw(_("Header requires exactly {0} parameter(s)").format(expected_header))

    if template.header_type in ("IMAGE", "DOCUMENT"):
        from urllib.parse import urlparse

        attach = str(attach or "").strip()
        if not attach:
            frappe.throw(_("This template requires header media"))

        if attach.startswith("/private/files/"):
            frappe.throw(_("Private files cannot be used as WhatsApp template media"))

        if attach.startswith("/files/"):
            file_record = frappe.db.get_value(
                "File",
                {"file_url": attach},
                ["file_url", "is_private"],
                as_dict=True,
            )
            if not file_record or file_record.is_private:
                frappe.throw(_("A valid public Frappe file is required for header media"))

        elif attach.startswith("https://"):
            parsed_url = urlparse(attach)
            if not parsed_url.hostname or parsed_url.username or parsed_url.password:
                frappe.throw(_("Please provide a valid HTTPS media URL"))

        else:
            frappe.throw(_("Header media must be a valid HTTPS URL or public Frappe file"))

    try:
        dynamic_values = frappe.parse_json(dynamic_button_parameters) if isinstance(dynamic_button_parameters, str) else (dynamic_button_parameters or {})
    except Exception:
        frappe.throw(_("Dynamic button parameters are invalid"))
    if not isinstance(dynamic_values, dict):
        frappe.throw(_("Dynamic button parameters must be an object"))

    valid_dynamic_indexes = {
        str(i) for i, button in enumerate(template.buttons or [])
        if button.button_type == "Visit Website" and button.url_type == "Dynamic"
    }
    if set(dynamic_values) - valid_dynamic_indexes:
        frappe.throw(_("Unexpected dynamic button parameter"))

    for index in valid_dynamic_indexes:
        value = str(dynamic_values.get(index) or "").strip()
        if not value or len(value) > 2000:
            frappe.throw(_("Dynamic website button {0} requires a valid value").format(int(index) + 1))
        dynamic_values[index] = value

    request_payload = {
        "phone": phone,
        "template": template.name,
        "body": body_values,
        "header": header_values,
        "buttons": dynamic_values,
        "attach": attach or "",
        "filename": str(filename or "").strip()[:255],
    }
    canonical_payload = json.dumps(
        request_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    fingerprint = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()

    # Check legacy Redis records before creating a new DB reservation.
    legacy_result = _legacy_marketing_request_response(
        frappe.session.user, request_id, fingerprint
    )
    if legacy_result is not None:
        return legacy_result

    request, created = reserve_request(
        user=frappe.session.user,
        request_id=request_id,
        payload_hash=fingerprint,
        phone=phone,
        template_name=template.name,
    )

    if not created:
        return _request_response(request, duplicate=True)

    doc = frappe.get_doc({
        "doctype": "WhatsApp Message",
        "type": "Outgoing",
        "to": phone,
        "message_type": "Template",
        "content_type": "text",
        "template": template.name,
        "message": template.template or template.template_name,
        "attach": attach or None,
    })

    # Central Inbox only: persist first, dispatch once after commit.
    doc.flags.inbox_deferred_send = True
    doc.flags.inbox_template_params = {
        "body_parameters": body_values,
        "header_parameters": header_values,
        "dynamic_button_parameters": dynamic_values,
        "filename": str(filename or "").strip()[:255],
    }

    return _dispatch_reserved_message(request, doc)
