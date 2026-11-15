frappe.pages["whatsapp-inbox"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("WhatsApp Inbox"),
        single_column: true
    });

    const root = $(`
        <div class="sproflow-wa-inbox">
            <div class="wa-sidebar">
                <div class="wa-search">
                    <input type="text" class="form-control wa-search-input"
                        placeholder="${__("Search contacts or messages")}">
                </div>
                <div class="wa-conversations"></div>
            </div>
            <div class="wa-chat">
                <div class="wa-empty">
                    <h4>${__("WhatsApp Inbox")}</h4>
                    <p>${__("Select a conversation to view messages")}</p>
                </div>
                <div class="wa-chat-header hidden"></div>
                <div class="wa-messages hidden"></div>
                <div class="wa-compose hidden">
                    <div class="wa-compose-tools">
                        <select class="form-control wa-compose-mode">
                            <option value="text">${__("Text Message")}</option>
                            <option value="template">${__("Marketing Template")}</option>
                        </select>
                        <div class="wa-template-panel hidden">
                            <select class="form-control wa-template-select">
                                <option value="">${__("Select approved marketing template")}</option>
                            </select>
                            <div class="wa-template-preview"></div>
                            <div class="wa-template-parameters"></div>
                        </div>
                    </div>
                    <textarea class="form-control wa-message-input"
                        rows="2" placeholder="${__("Type a message...")}"></textarea>
                    <button class="btn btn-primary wa-send">${__("Send")}</button>
                </div>
            </div>
        </div>
    `).appendTo(page.main);

    $("<style>").text(`
        .sproflow-wa-inbox {
            display:flex; height:calc(100vh - 145px); min-height:480px;
            border:1px solid var(--border-color); border-radius:8px;
            overflow:hidden; background:var(--card-bg);
        }
        .wa-sidebar { width:320px; min-width:260px; border-right:1px solid var(--border-color); display:flex; flex-direction:column; }
        .wa-search { padding:12px; border-bottom:1px solid var(--border-color); }
        .wa-conversations { overflow-y:auto; flex:1; }
        .wa-contact { padding:13px; border-bottom:1px solid var(--border-color); cursor:pointer; }
        .wa-contact:hover, .wa-contact.active { background:var(--subtle-fg); }
        .wa-contact-name { font-weight:600; }
        .wa-contact-preview { font-size:12px; color:var(--text-muted); margin-top:5px; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
        .wa-chat { flex:1; min-width:0; min-height:0; display:flex; flex-direction:column; }
        .wa-empty { margin:auto; text-align:center; color:var(--text-muted); }
        .wa-chat-header { padding:15px; font-weight:600; border-bottom:1px solid var(--border-color); }
        .wa-messages { flex:1 1 0; min-height:0; overflow-y:auto; padding:18px; display:flex; flex-direction:column; gap:10px; }
        .wa-bubble { max-width:75%; padding:10px 13px; border-radius:10px; white-space:pre-wrap; overflow-wrap:anywhere; }
        .wa-incoming { align-self:flex-start; background:var(--subtle-fg); }
        .wa-outgoing { align-self:flex-end; background:var(--blue-100); color:var(--text-color); }
        .wa-time { font-size:10px; color:var(--text-muted); text-align:right; margin-top:5px; }
        .wa-template-bubble { width:min(460px, 90%); }
        .wa-template-image { display:block; width:100%; max-height:230px; object-fit:cover; border-radius:7px; margin-bottom:10px; }
        .wa-template-name { font-weight:700; margin-bottom:8px; }
        .wa-template-body { white-space:pre-wrap; overflow-wrap:anywhere; }
        .wa-template-footer { color:var(--text-muted); font-size:12px; border-top:1px solid var(--border-color); margin-top:10px; padding-top:8px; }
        .wa-template-button { text-align:center; color:var(--text-color); border-top:1px solid var(--border-color); margin-top:8px; padding-top:8px; font-weight:600; }
        .wa-compose {
            display:flex; flex:0 0 auto; flex-direction:column; gap:10px;
            padding:12px; border-top:1px solid var(--border-color);
            max-height:min(48vh, 430px); overflow-y:auto;
            background:var(--card-bg);
        }
        .wa-compose-tools { display:flex; flex-direction:column; gap:10px; min-height:0; }
        .wa-compose-mode {
            min-height:44px; font-weight:700;
            border:2px solid var(--primary) !important;
            background:var(--control-bg) !important;
            box-shadow:0 0 0 2px var(--primary-light, rgba(59,130,246,.12));
        }
        .wa-template-select {
            min-height:40px; font-weight:600;
            border:1px solid var(--primary) !important;
        }
        .wa-template-panel {
            display:flex; flex-direction:column; gap:9px;
            min-height:0;
        }
        .wa-template-preview {
            max-height:clamp(110px, 20vh, 190px);
            overflow-y:auto; overscroll-behavior:contain;
            padding:12px; border:1px solid var(--border-color);
            border-radius:7px; white-space:pre-wrap; overflow-wrap:anywhere;
            background:var(--control-bg);
        }
        .wa-template-preview .wa-preview-title { font-weight:700; margin-bottom:7px; }
        .wa-template-preview .wa-preview-footer { color:var(--text-muted); font-size:12px; margin-top:8px; }
        .wa-template-parameters {
            display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr));
            gap:8px; max-height:clamp(75px, 14vh, 125px);
            overflow-y:auto; overscroll-behavior:contain;
        }
        .wa-template-field { display:flex; flex-direction:column; gap:4px; }
        .wa-template-field label { font-size:12px; color:var(--text-muted); }
        .wa-compose textarea { resize:vertical; min-height:65px; }
        .wa-compose .wa-send {
            flex:0 0 auto; position:sticky; bottom:0; z-index:2;
            min-height:42px; font-weight:700;
            box-shadow:0 -4px 10px var(--card-bg);
        }
        .wa-messages { min-height:0; }
        @media(max-height:650px) {
            .wa-compose { max-height:42vh; }
            .wa-template-preview { max-height:110px; }
            .wa-template-parameters { max-height:75px; }
        }
        @media(max-width:700px) {
            .wa-sidebar { width:38%; min-width:120px; }
            .wa-bubble { max-width:90%; }
        }
    `).appendTo(root);

    const conversations = root.find(".wa-conversations");
    const messages = root.find(".wa-messages");
    const header = root.find(".wa-chat-header");
    const empty = root.find(".wa-empty");
    const compose = root.find(".wa-compose");
    const input = root.find(".wa-message-input");
    let selectedPhone = null;
    let searchTimer = null;
    let selectedTemplate = null;
    let templateDetails = null;

    const composeMode = root.find(".wa-compose-mode");
    const templatePanel = root.find(".wa-template-panel");
    const templateSelect = root.find(".wa-template-select");
    const templatePreview = root.find(".wa-template-preview");
    const templateParameters = root.find(".wa-template-parameters");
    const sendButton = root.find(".wa-send");

    function call(method, args, callback, errorCallback) {
        frappe.call({
            method: "frappe_whatsapp.frappe_whatsapp.api.central_inbox." + method,
            args: args || {},
            callback: function (r) {
                if (callback) callback(r.message);
            },
            error: function (r) {
                if (errorCallback) errorCallback(r);
            }
        });
    }

    function loadConversations(search) {
        call("get_conversations", {search: search || ""}, function (data) {
            conversations.empty();

            if (!data || !data.length) {
                conversations.text(__("No conversations found"));
                return;
            }

            data.forEach(function (item) {
                const row = $(`
                    <div class="wa-contact">
                        <div class="wa-contact-name"></div>
                        <div class="wa-contact-preview"></div>
                    </div>
                `);

                row.find(".wa-contact-name").text(item.profile_name || item.phone);
                row.find(".wa-contact-preview").text(item.last_message || item.last_message_type || "");
                row.attr("data-phone", item.phone);

                if (selectedPhone === item.phone) row.addClass("active");

                row.on("click", function () {
                    selectedPhone = item.phone;
                    conversations.find(".wa-contact").removeClass("active");
                    row.addClass("active");
                    loadMessages();
                });

                conversations.append(row);
            });
        });
    }

    function loadMessages() {
        if (!selectedPhone) return;

        empty.addClass("hidden");
        header.removeClass("hidden").text(selectedPhone);
        messages.removeClass("hidden").empty();
        compose.removeClass("hidden");

        call("get_messages", {phone: selectedPhone}, function (data) {
            messages.empty();

            (data || []).forEach(function (item) {
                const outgoing = item.type === "Outgoing";
                const bubble = $('<div class="wa-bubble"></div>')
                    .addClass(outgoing ? "wa-outgoing" : "wa-incoming");

                const template = item.template_display;

                if (item.message_type === "Template" && template) {
                    bubble.addClass("wa-template-bubble");

                    if (template.header_type === "IMAGE" && template.sample) {
                        const image = $("<img>")
                            .addClass("wa-template-image")
                            .attr("src", template.sample)
                            .attr("alt", __("Template image preview"));
                        bubble.append(image);
                    }

                    const templateName = $("<div></div>")
                        .addClass("wa-template-name")
                        .text(template.name || __("WhatsApp Template"));
                    bubble.append(templateName);

                    const body = $("<div></div>")
                        .addClass("wa-template-body")
                        .text(template.body || item.message || __("Template body unavailable"));
                    bubble.append(body);

                    if (template.footer) {
                        bubble.append(
                            $("<div></div>")
                                .addClass("wa-template-footer")
                                .text(template.footer)
                        );
                    }

                    (template.buttons || []).forEach(function (button) {
                        if (button.label) {
                            bubble.append(
                                $("<div></div>")
                                    .addClass("wa-template-button")
                                    .text(button.label)
                            );
                        }
                    });
                } else {
                    bubble.text(item.message || "[" + (item.content_type || "message") + "]");
                }

                const time = $('<div class="wa-time"></div>');
                time.text(frappe.datetime.str_to_user(item.creation) +
                    (outgoing && item.status ? " · " + item.status : ""));

                bubble.append(time);
                messages.append(bubble);
            });

            messages.scrollTop(messages[0].scrollHeight);
        });
    }


    function loadMarketingTemplates() {
        templateSelect.prop("disabled", true);
        call("get_marketing_templates", {}, function (data) {
            templateSelect.empty().append(
                $("<option>").val("").text(__("Select approved marketing template"))
            );
            (data || []).forEach(function (item) {
                const label = (item.template_name || item.name) +
                    " (" + (item.language_code || item.language || "") + ")";
                templateSelect.append(
                    $("<option>").val(item.name).text(label)
                );
            });
            templateSelect.prop("disabled", false);
        }, function () {
            templateSelect.prop("disabled", false);
            frappe.show_alert({
                message: __("Could not load Marketing Templates. Check template permissions."),
                indicator: "red"
            });
        });
    }

    function addTemplateField(label, key, index, value) {
        const field = $('<div class="wa-template-field"></div>');
        field.append($("<label>").text(label));
        const control = $('<input type="text" class="form-control">')
            .attr("data-kind", key)
            .attr("data-index", index)
            .attr("placeholder", label)
            .val(value || "");
        field.append(control);
        templateParameters.append(field);
    }

    function renderTemplateDetails(data) {
        templateDetails = data;
        templatePreview.empty();
        templateParameters.empty();

        const previewTitle = $("<div class='wa-preview-title'></div>")
            .text(data.template_name || data.actual_name || data.name);
        templatePreview.append(previewTitle);

        let body = data.body || "";
        (data.body_variables || []).forEach(function (index) {
            const value = $("<span>").text("{{" + index + "}}").text();
            body = body.replace(new RegExp("\\\\{\\\\{\\\\s*" + index + "\\\\s*\\\\}\\\\}"), value);
            addTemplateField(__("Body parameter {0}", [index]), "body", index - 1);
        });
        templatePreview.append($("<div></div>").text(body || __("No body preview available")));

        if (data.footer) {
            templatePreview.append(
                $("<div class='wa-preview-footer'></div>").text(data.footer)
            );
        }

        if (data.header_type === "TEXT") {
            (data.header_variables || []).forEach(function (index) {
                addTemplateField(__("Header parameter {0}", [index]), "header", index - 1);
            });
            if (data.header && !(data.header_variables || []).length) {
                templatePreview.prepend($("<div></div>").text(data.header));
            }
        } else if (data.header_type === "IMAGE" || data.header_type === "DOCUMENT") {
            addTemplateField(
                data.header_type === "IMAGE" ? __("Header image URL or file path") : __("Header document URL or file path"),
                "media", 0
            );
        }

        (data.buttons || []).forEach(function (button, index) {
            if (button.type === "Visit Website" && button.url_type === "Dynamic") {
                addTemplateField(
                    __("Dynamic website button {0}", [index + 1]),
                    "dynamic", index
                );
            }
            if (button.label) {
                templatePreview.append(
                    $("<div class='wa-template-button'></div>").text(button.label)
                );
            }
        });
    }

    function loadTemplateDetails(name) {
        templateDetails = null;
        templatePreview.empty();
        templateParameters.empty();
        if (!name) return;

        templateSelect.prop("disabled", true);
        call("get_marketing_template_details", {template_name: name}, function (data) {
            templateSelect.prop("disabled", false);
            if (data) {
                selectedTemplate = name;
                renderTemplateDetails(data);
            }
        }, function () {
            templateSelect.prop("disabled", false);
            selectedTemplate = null;
            frappe.show_alert({
                message: __("Could not load template details."),
                indicator: "red"
            });
        });
    }

    function sendMarketingTemplate() {
        if (!selectedPhone || !selectedTemplate || !templateDetails) {
            frappe.show_alert({message: __("Select a Marketing Template first."), indicator: "orange"});
            return;
        }

        const values = {body: [], header: [], dynamic: {}};
        let media = "";

        templateParameters.find("input").each(function () {
            const kind = $(this).attr("data-kind");
            const index = Number($(this).attr("data-index"));
            const value = $(this).val().trim();

            if (kind === "body") values.body[index] = value;
            else if (kind === "header") values.header[index] = value;
            else if (kind === "dynamic") values.dynamic[String(index)] = value;
            else if (kind === "media") media = value;
        });

        const required = values.body.concat(values.header);
        if (required.some(function (value) { return !value; })) {
            frappe.show_alert({message: __("Please fill all template parameters."), indicator: "orange"});
            return;
        }

        if ((templateDetails.header_type === "IMAGE" || templateDetails.header_type === "DOCUMENT") && !media) {
            frappe.show_alert({message: __("Please provide header media."), indicator: "orange"});
            return;
        }

        const storageKey = "sproflow-wa-inbox-request:" + selectedPhone + ":" + selectedTemplate;
        const requestPayload = JSON.stringify({
            phone: selectedPhone,
            template_name: selectedTemplate,
            body: values.body,
            header: values.header,
            dynamic: values.dynamic,
            attach: media
        });

        let savedRequests = [];
        try {
            const storedRequests = JSON.parse(sessionStorage.getItem(storageKey) || "[]");
            savedRequests = Array.isArray(storedRequests)
                ? storedRequests
                : (storedRequests && storedRequests.request_id ? [storedRequests] : []);
        } catch (e) {
            frappe.show_alert({
                message: __("Cannot read the saved template request. Message was not sent. Check browser storage and message status before retrying."),
                indicator: "red"
            });
            return;
        }

        let savedRequest = savedRequests.find(function (item) {
            return item && item.payload === requestPayload && item.request_id;
        });

        if (!savedRequest) {
            const requestId = (window.crypto && window.crypto.randomUUID)
                ? window.crypto.randomUUID()
                : (Date.now().toString(36) + "-" + Math.random().toString(36).slice(2) + "-" + Math.random().toString(36).slice(2));
            savedRequest = {payload: requestPayload, request_id: requestId};
            savedRequests.push(savedRequest);
            try {
                sessionStorage.setItem(storageKey, JSON.stringify(savedRequests));
            } catch (e) {
                frappe.show_alert({
                    message: __("Cannot save the template request ID. Message was not sent. Check browser storage before retrying."),
                    indicator: "red"
                });
                return;
            }
        }

        const requestId = savedRequest.request_id;

        sendButton.prop("disabled", true);
        call("send_marketing_template", {
            phone: selectedPhone,
            request_id: requestId,
            template_name: selectedTemplate,
            body_parameters: JSON.stringify(values.body),
            header_parameters: JSON.stringify(values.header),
            dynamic_button_parameters: JSON.stringify(values.dynamic),
            attach: media
        }, function (result) {
            sendButton.prop("disabled", false);
            if (result) {
                if (result.status === "Success") {
                    try {
                        const currentRequests = JSON.parse(
                            sessionStorage.getItem(storageKey) || "[]"
                        );
                        const remainingRequests = Array.isArray(currentRequests)
                            ? currentRequests.filter(function (item) {
                                return !item || item.request_id !== requestId;
                            })
                            : [];

                        if (remainingRequests.length) {
                            sessionStorage.setItem(storageKey, JSON.stringify(remainingRequests));
                        } else {
                            sessionStorage.removeItem(storageKey);
                        }
                    } catch (e) {
                        // Storage cleanup failure must not trigger another send.
                    }
                }
                frappe.show_alert({
                    message: result.duplicate && result.status === "Processing"
                        ? __("This request is already processing. Do not resend it yet.")
                        : __("Template submission result: ") + (result.status || __("Submitted")),
                    indicator: result.status === "Success" ? "green" : "orange"
                });
                loadMessages();
                loadConversations(root.find(".wa-search-input").val());
            }
        }, function () {
            sendButton.prop("disabled", false);
            frappe.show_alert({
                message: __("Template send failed. Check message status before retrying."),
                indicator: "red"
            });
        });
    }

    function sendMessage() {
        if (composeMode.val() === "template") {
            sendMarketingTemplate();
            return;
        }

        const text = input.val().trim();
        if (!selectedPhone || !text) return;

        const storageKey = "sproflow-wa-inbox-text-requests:" + selectedPhone;
        let savedRequests = [];

        try {
            savedRequests = JSON.parse(sessionStorage.getItem(storageKey) || "[]");
            if (!Array.isArray(savedRequests)) savedRequests = [];
        } catch (e) {
            frappe.show_alert({
                message: __("Cannot read the saved text request. Message was not sent. Check browser storage and message status before retrying."),
                indicator: "red"
            });
            return;
        }

        let savedRequest = savedRequests.find(function (item) {
            return item && item.payload === text && item.request_id;
        });

        if (!savedRequest) {
            const requestId = (window.crypto && window.crypto.randomUUID)
                ? window.crypto.randomUUID()
                : (Date.now().toString(36) + "-" + Math.random().toString(36).slice(2) + "-" + Math.random().toString(36).slice(2));

            savedRequest = {payload: text, request_id: requestId};
            savedRequests.push(savedRequest);

            try {
                sessionStorage.setItem(storageKey, JSON.stringify(savedRequests));
            } catch (e) {
                frappe.show_alert({
                    message: __("Cannot save the text request ID. Message was not sent. Check browser storage before retrying."),
                    indicator: "red"
                });
                return;
            }
        }

        const requestId = savedRequest.request_id;

        sendButton.prop("disabled", true);

        call("send_message", {
            phone: selectedPhone,
            message: text,
            request_id: requestId
        }, function (result) {
            sendButton.prop("disabled", false);

            if (result) {
                if (result.status === "Success") {
                    try {
                        const currentRequests = JSON.parse(sessionStorage.getItem(storageKey) || "[]");
                        const remainingRequests = Array.isArray(currentRequests)
                            ? currentRequests.filter(function (item) {
                                return !item || item.request_id !== requestId;
                            })
                            : [];

                        if (remainingRequests.length) {
                            sessionStorage.setItem(storageKey, JSON.stringify(remainingRequests));
                        } else {
                            sessionStorage.removeItem(storageKey);
                        }
                    } catch (e) {
                        // A storage cleanup failure must not trigger another send.
                    }

                    if (input.val().trim() === text) {
                        input.val("");
                    }
                }

                frappe.show_alert({
                    message: result.duplicate && result.status !== "Success"
                        ? __("This request already exists. Check its status before taking further action.")
                        : __("Message submission result: ") + (result.status || __("Submitted")),
                    indicator: result.status === "Success" ? "green" : "orange"
                });

                loadMessages();
                loadConversations(root.find(".wa-search-input").val());
            }
        }, function () {
            sendButton.prop("disabled", false);
            frappe.show_alert({
                message: __("Message outcome is not confirmed. The same Request ID is retained; check message status before any retry."),
                indicator: "orange"
            });
        });
    }

    composeMode.on("change", function () {
        const isTemplate = this.value === "template";
        templatePanel.toggleClass("hidden", !isTemplate);
        input.toggleClass("hidden", isTemplate);
        sendButton.text(isTemplate ? __("Send Template") : __("Send"));
        if (isTemplate && !templateSelect.data("loaded")) {
            templateSelect.data("loaded", true);
            loadMarketingTemplates();
        }
    });

    templateSelect.on("change", function () {
        selectedTemplate = this.value || null;
        loadTemplateDetails(selectedTemplate);
    });

    root.find(".wa-send").on("click", sendMessage);

    input.on("keydown", function (e) {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            sendMessage();
        }
    });

    root.find(".wa-search-input").on("input", function () {
        clearTimeout(searchTimer);
        const value = this.value;
        searchTimer = setTimeout(function () {
            loadConversations(value);
        }, 300);
    });

    page.set_primary_action(__("Refresh"), function () {
        loadConversations(root.find(".wa-search-input").val());
        if (selectedPhone) loadMessages();
    }, "refresh");

    loadConversations();
};
