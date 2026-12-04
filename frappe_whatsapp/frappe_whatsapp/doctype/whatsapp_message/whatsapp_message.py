# Copyright (c) 2022, Shridhar Patil and contributors
# For license information, please see license.txt
import json
import frappe
from frappe import _, throw
from frappe.model.document import Document
from frappe.integrations.utils import make_post_request

from frappe_whatsapp.utils import get_whatsapp_account, format_number

class WhatsAppMessage(Document):
    def validate(self):
        self.set_whatsapp_account()

    def on_update(self):
        self.update_profile_name()

    def update_profile_name(self):
        number = self.get("from")
        if not number:
            return
        from_number = format_number(number)

        if (
            self.has_value_changed("profile_name")
            and self.profile_name
            and from_number
            and frappe.db.exists("WhatsApp Profiles", {"number": from_number})
        ):
            profile_id = frappe.get_value("WhatsApp Profiles", {"number": from_number}, "name")
            frappe.db.set_value("WhatsApp Profiles", profile_id, "profile_name", self.profile_name)

    def create_whatsapp_profile(self):
        number = format_number(self.get("from") or self.to)
        if not frappe.db.exists("WhatsApp Profiles", {"number": number}):
            frappe.get_doc({
                "doctype": "WhatsApp Profiles",
                "profile_name": self.profile_name,
                "number": number,
                "whatsapp_account": self.whatsapp_account
            }).insert(ignore_permissions=True)

    def set_whatsapp_account(self):
        """Set whatsapp account to default if missing"""
        if not self.whatsapp_account:
            account_type = 'outgoing' if self.type == 'Outgoing' else 'incoming'
            default_whatsapp_account = get_whatsapp_account(account_type=account_type)
            if not default_whatsapp_account:
                throw(_("Please set a default outgoing WhatsApp Account or Select available WhatsApp Account"))
            else:
                self.whatsapp_account = default_whatsapp_account.name

    """Send whats app messages."""
    def before_insert(self):
        """Send message."""
        self.set_whatsapp_account()
        # Route to template path when a template is selected,
        # since message_type is read_only and cannot be set from the UI.
        if self.template:
            self.message_type = "Template"
        # Central Inbox sends only after the message is persisted.
        if not self.flags.get("inbox_deferred_send"):
            self.send_outgoing()

        self.create_whatsapp_profile()

    def send_outgoing(self):
        """Dispatch an Outgoing message to Meta.

        Called from `before_insert` for first-time sends and from bulk
        retry for re-sending Failed messages. No-op for non-Outgoing docs.
        On non-template sends, raises and sets status to Failed on error;
        on template sends, `send_template` -> `notify` raises on error.
        """
        if self.type != "Outgoing":
            return

        if self.message_type != "Template":
            if self.attach and not self.attach.startswith("http"):
                link = frappe.utils.get_url() + "/" + self.attach
            else:
                link = self.attach

            data = {
                "messaging_product": "whatsapp",
                "to": format_number(self.to),
                "type": self.content_type,
            }
            if self.is_reply and self.reply_to_message_id:
                data["context"] = {"message_id": self.reply_to_message_id}
            if self.content_type in ["document", "image", "video"]:
                data[self.content_type.lower()] = {
                    "link": link,
                    "caption": self.message,
                }
            elif self.content_type == "reaction":
                data["reaction"] = {
                    "message_id": self.reply_to_message_id,
                    "emoji": self.message,
                }
            elif self.content_type == "text":
                data["text"] = {"preview_url": True, "body": self.message}

            elif self.content_type == "audio":
                data["audio"] = {"link": link}

            elif self.content_type == "interactive":
                # Interactive message (buttons or list)
                data["type"] = "interactive"
                buttons_data = json.loads(self.buttons) if isinstance(self.buttons, str) else self.buttons

                if isinstance(buttons_data, list) and len(buttons_data) > 3:
                    # Use list message for more than 3 options (max 10)
                    data["interactive"] = {
                        "type": "list",
                        "body": {"text": self.message},
                        "action": {
                            "button": "Select Option",
                            "sections": [{
                                "title": "Options",
                                "rows": [
                                    {"id": btn["id"], "title": btn["title"], "description": btn.get("description", "")}
                                    for btn in buttons_data[:10]
                                ]
                            }]
                        }
                    }
                else:
                    # Use button message for 3 or fewer options
                    data["interactive"] = {
                        "type": "button",
                        "body": {"text": self.message},
                        "action": {
                            "buttons": [
                                {
                                    "type": "reply",
                                    "reply": {"id": btn["id"], "title": btn["title"]}
                                }
                                for btn in buttons_data[:3]
                            ]
                        }
                    }

            elif self.content_type == "flow":
                # WhatsApp Flow message
                if not self.flow:
                    frappe.throw(_("WhatsApp Flow is required for flow content type"))

                flow_doc = frappe.get_doc("WhatsApp Flow", self.flow)

                if not flow_doc.flow_id:
                    frappe.throw(_("Flow must be created on WhatsApp before sending"))

                # Determine flow mode - draft flows can be tested with mode: "draft"
                flow_mode = None
                if flow_doc.status != "Published":
                    flow_mode = "draft"
                    frappe.msgprint(_("Sending flow in draft mode (for testing only)"), indicator="orange")

                # Get first screen if not specified
                flow_screen = self.flow_screen
                if not flow_screen and flow_doc.screens:
                    flow_screen = flow_doc.screens[0].screen_id

                data["type"] = "interactive"
                data["interactive"] = {
                    "type": "flow",
                    "body": {"text": self.message or "Please fill out the form"},
                    "action": {
                        "name": "flow",
                        "parameters": {
                            "flow_message_version": "3",
                            "flow_id": flow_doc.flow_id,
                            "flow_cta": self.flow_cta or flow_doc.flow_cta or "Open",
                            "flow_action": "navigate",
                            "flow_action_payload": {
                                "screen": flow_screen
                            }
                        }
                    }
                }

                # Add draft mode for testing unpublished flows
                if flow_mode:
                    data["interactive"]["action"]["parameters"]["mode"] = flow_mode

                # Add flow token - generate one if not provided (required by WhatsApp)
                flow_token = self.flow_token or frappe.generate_hash(length=16)
                data["interactive"]["action"]["parameters"]["flow_token"] = flow_token

            try:
                self.notify(data)
                self.status = "Success"
            except Exception as e:
                # Central Inbox preserves the outcome classified by notify().
                # Normal WhatsApp sends retain the existing Failed behavior.
                if self.flags.get("inbox_deferred_send"):
                    raise

                self.status = "Failed"
                frappe.throw(f"Failed to send message {str(e)}")
        elif not self.message_id:
            self.send_template()

    def send_template(self):
        """Send template."""
        template = frappe.get_doc("WhatsApp Templates", self.template)
        data = {
            "messaging_product": "whatsapp",
            "to": format_number(self.to),
            "type": "template",
            "template": {
                "name": template.actual_name or template.template_name,
                "language": {"code": template.language_code},
                "components": [],
            },
        }

        # Inbox-only runtime parameters. Existing Voucher/template flow remains unchanged.
        inbox_params = self.flags.get("inbox_template_params")
        if inbox_params:
            components = []
            body_values = inbox_params.get("body_parameters") or []
            body_parameters = [
                {"type": "text", "text": str(value)}
                for value in body_values
            ]
            if body_parameters:
                components.append({"type": "body", "parameters": body_parameters})

            header_type = template.header_type or ""
            if header_type == "TEXT":
                values = inbox_params.get("header_parameters") or []
                if values:
                    components.append({
                        "type": "header",
                        "parameters": [{"type": "text", "text": str(v)} for v in values],
                    })
            elif header_type in ("IMAGE", "DOCUMENT"):
                if not self.attach:
                    frappe.throw(_("Please attach the required template header media"))
                url = self.attach if self.attach.startswith(("https://", "http://")) else (
                    frappe.utils.get_url() + (self.attach if self.attach.startswith("/") else "/" + self.attach)
                )
                media_type = header_type.lower()
                media = {"link": url}
                if media_type == "document":
                    media["filename"] = inbox_params.get("filename") or "document"
                components.append({
                    "type": "header",
                    "parameters": [{"type": media_type, media_type: media}],
                })

            dynamic_values = inbox_params.get("dynamic_button_parameters") or {}
            for index, button in enumerate(template.buttons or []):
                if button.button_type == "Quick Reply":
                    components.append({
                        "type": "button",
                        "sub_type": "quick_reply",
                        "index": str(index),
                        "parameters": [{"type": "payload", "payload": button.button_label or "reply"}],
                    })
                elif button.button_type == "Visit Website" and button.url_type == "Dynamic":
                    value = dynamic_values.get(str(index))
                    if not value:
                        frappe.throw(_("A value is required for dynamic website button {0}").format(index + 1))
                    components.append({
                        "type": "button",
                        "sub_type": "url",
                        "index": str(index),
                        "parameters": [{"type": "text", "text": str(value)}],
                    })

            data["template"]["components"] = components
            self.template_parameters = json.dumps(body_values)
            self.template_header_parameters = json.dumps(
                inbox_params.get("header_parameters") or []
            )
            self.notify(data)
            self.status = "Success"
            return

        parameters = []
        template_parameters = []
        if template.sample_values:
            field_names = template.field_names.split(",") if template.field_names else template.sample_values.split(",")

            if self.body_param is not None:
                params = list(json.loads(self.body_param).values())
                for param in params:
                    parameters.append({"type": "text", "text": param})
                    template_parameters.append(param)
            elif self.flags.custom_ref_doc:
                custom_values = self.flags.custom_ref_doc
                for field_name in field_names:
                    value = custom_values.get(field_name.strip())
                    parameters.append({"type": "text", "text": value})
                    template_parameters.append(value)                    

            else:
                ref_doc = frappe.get_doc(self.reference_doctype, self.reference_name)
                for field_name in field_names:
                    value = ref_doc.get_formatted(field_name.strip())
                    parameters.append({"type": "text", "text": value})
                    template_parameters.append(value)

            self.template_parameters = json.dumps(template_parameters)

        # Always add the body component, even if parameters list is empty
        data["template"]["components"].append({
            "type": "body",
            "parameters": parameters,
        })

        if template.header_type:
            if self.attach:
                if self.attach.startswith("http"):
                    url = f'{self.attach}'
                else:
                    url = f'{frappe.utils.get_url()}{self.attach}'
                if template.header_type == 'IMAGE':
                    data['template']['components'].append({
                        "type": "header",
                        "parameters": [{
                            "type": "image",
                            "image": {
                                "link": url
                            }
                        }]
                    })

                elif template.header_type == 'DOCUMENT':
                    data['template']['components'].append({
                        "type": "header",
                        "parameters": [{
                            "type": "document",
                            "document": {
                                "link": url,
                                "filename": "document.pdf"  # should be configurable
                            }
                        }]
                    })

            elif template.sample:
                if template.header_type == 'IMAGE':
                    if template.sample.startswith("http"):
                        url = f'{template.sample}'
                    else:
                        url = f'{frappe.utils.get_url()}{template.sample}'
                    data['template']['components'].append({
                        "type": "header",
                        "parameters": [{
                            "type": "image",
                            "image": {
                                "link": url
                            }
                        }]
                    })

        # We check this before standard buttons because MPM is an interactive action
        has_mpm = False
        if self.product_catalog_json:
            try:
                catalog_data = json.loads(self.product_catalog_json)
                data['template']['components'].append({
                    "type": "button",
                    "sub_type": "mpm",
                    "index": "0",
                    "parameters": [
                        {
                            "type": "action",
                            "action": catalog_data
                        }
                    ]
                })
                has_mpm = True
            except Exception as e:
                frappe.log_error(f"Failed to parse Product Catalog JSON: {str(e)}", "WhatsApp MPM Error")

        if template.buttons:
            # Only buttons with *runtime* parameters go into components.
            # Static Call Phone and static Visit Website buttons are applied
            # by Meta from the approved template — sending them here yields
            # "sub_type must be one of {...}" errors since Meta no longer
            # accepts `phone_number`. See issue #188.
            button_parameters = []
            for idx, btn in enumerate(template.buttons):
                # Shift index if MPM was added at index 0
                current_idx = str(idx + 1) if has_mpm else str(idx)

                if btn.button_type == "Quick Reply":
                    button_parameters.append({
                        "type": "button",
                        "sub_type": "quick_reply",
                        "index": current_idx,
                        "parameters": [{"type": "payload", "payload": btn.button_label}]
                    })
                elif btn.button_type == "Visit Website" and btn.url_type == "Dynamic":
                    ref_doc = frappe.get_doc(self.reference_doctype, self.reference_name)
                    url = ref_doc.get_formatted(btn.website_url)
                    button_parameters.append({
                        "type": "button",
                        "sub_type": "url",
                        "index": current_idx,
                        "parameters": [{"type": "text", "text": url}]
                    })

            if button_parameters:
                data['template']['components'].extend(button_parameters)

        self.notify(data)

    def notify(self, data):
        """Send WhatsApp message and classify Central Inbox outcomes."""
        whatsapp_account = frappe.get_doc(
            "WhatsApp Account",
            self.whatsapp_account,
        )
        token = whatsapp_account.get_password("token")

        headers = {
            "authorization": f"Bearer {token}",
            "content-type": "application/json",
        }

        inbox_send = bool(self.flags.get("inbox_deferred_send"))
        session = None

        try:
            request_kwargs = {}

            if inbox_send:
                import requests
                from requests.adapters import HTTPAdapter

                # Disable automatic retries for non-idempotent Meta POST.
                session = requests.Session()
                adapter = HTTPAdapter(max_retries=0)
                session.mount("https://", adapter)
                session.mount("http://", adapter)

                request_kwargs = {
                    "session": session,
                    "timeout": (5, 30),
                }

            try:
                response = make_post_request(
                    f"{whatsapp_account.url}/{whatsapp_account.version}/{whatsapp_account.phone_id}/messages",
                    headers=headers,
                    data=json.dumps(data),
                    **request_kwargs,
                )
            finally:
                if session is not None:
                    session.close()

            messages = response.get("messages") if isinstance(response, dict) else None
            message_id = (
                messages[0].get("id")
                if messages and isinstance(messages[0], dict)
                else None
            )

            if not message_id:
                if inbox_send:
                    self.flags.inbox_send_outcome = "UNKNOWN"
                    self.status = "Unknown"
                raise RuntimeError(
                    "WhatsApp API response did not contain a message ID"
                )

            self.message_id = message_id

            if inbox_send:
                self.flags.inbox_send_outcome = "META_ACCEPTED"

        except Exception as e:
            integration_request = getattr(
                frappe.flags, "integration_request", None
            )

            response_obj = getattr(e, "response", None) or integration_request
            payload = {}

            if inbox_send and response_obj is not None:
                try:
                    payload = response_obj.json()
                except Exception:
                    payload = {}
            elif integration_request is not None:
                try:
                    payload = integration_request.json()
                except Exception:
                    payload = {}

            error = payload.get("error", {}) if isinstance(payload, dict) else {}

            if inbox_send:
                status_code = getattr(response_obj, "status_code", None)

                # Only a structured Meta 4xx error is treated as a
                # definitive rejection. All ambiguous outcomes stop as UNKNOWN.
                definitive_rejection = (
                    isinstance(status_code, int)
                    and 400 <= status_code < 500
                    and isinstance(error, dict)
                    and isinstance(error.get("code"), int)
                )

                if definitive_rejection:
                    self.flags.inbox_send_outcome = "FAILED"
                    self.status = "Failed"
                else:
                    self.flags.inbox_send_outcome = "UNKNOWN"
                    self.status = "Unknown"
            else:
                self.status = "Failed"

            detail = (
                error.get("message")
                or error.get("Error")
                or str(e)
            )

            try:
                frappe.log_error(
                    message=(
                        f"WhatsApp API Error: {detail}\n"
                        f"HTTP Status: {status_code if inbox_send else 'N/A'}"
                    ),
                    title="WhatsApp Send Failed",
                )
            except Exception:
                pass

            raise


    def format_number(self, number):
        """Format number."""
        if number.startswith("+"):
            number = number[1 : len(number)]

        return number

    @frappe.whitelist()
    def send_read_receipt(self):
        data = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": self.message_id
        }

        settings = frappe.get_doc(
            "WhatsApp Account",
            self.whatsapp_account,
        )

        token = settings.get_password("token")

        headers = {
            "authorization": f"Bearer {token}",
            "content-type": "application/json",
        }
        try:
            response = make_post_request(
                f"{settings.url}/{settings.version}/{settings.phone_id}/messages",
                headers=headers,
                data=json.dumps(data),
            )

            if response.get("success"):
                self.status = "marked as read"
                self.save()
                return response.get("success")

        except Exception as e:
            integration_request = getattr(
                frappe.flags, "integration_request", None
            )
            try:
                payload = integration_request.json() if integration_request else {}
            except Exception:
                payload = {}

            error = payload.get("error", {}) if isinstance(payload, dict) else {}
            detail = error.get("message") or error.get("Error") or str(e)
            frappe.log_error(
                message=f"WhatsApp API Error: {detail}",
                title="WhatsApp Read Receipt Error",
            )


def on_doctype_update():
    frappe.db.add_index("WhatsApp Message", ["reference_doctype", "reference_name"])


@frappe.whitelist()
def send_template(to, reference_doctype, reference_name, template):
    try:
        doc = frappe.get_doc({
            "doctype": "WhatsApp Message",
            "to": to,
            "type": "Outgoing",
            "message_type": "Template",
            "reference_doctype": reference_doctype,
            "reference_name": reference_name,
            "content_type": "text",
            "template": template
        })

        doc.save()
    except Exception as e:
        raise e
