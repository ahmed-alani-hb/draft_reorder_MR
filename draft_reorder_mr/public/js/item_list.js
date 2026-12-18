// Copyright (c) 2026, Honey Bird and contributors
// For license information, please see license.txt

// Re-order status badge in the Item list. Loaded after ERPNext's item_list.js, so it
// extends those settings instead of replacing them.
(() => {
	const STATUS_FIELD = "custom_reorder_status";
	const COLORS = { Critical: "red", Low: "yellow", OK: "green" };

	const settings = (frappe.listview_settings["Item"] = frappe.listview_settings["Item"] || {});
	if (settings.__draft_reorder_mr_patched) return;
	settings.__draft_reorder_mr_patched = true;

	settings.add_fields = settings.add_fields || [];
	if (!settings.add_fields.includes(STATUS_FIELD)) {
		settings.add_fields.push(STATUS_FIELD);
	}

	const original_get_indicator = settings.get_indicator;

	settings.get_indicator = function (doc) {
		const original = original_get_indicator
			? original_get_indicator.call(this, doc)
			: undefined;

		// Disabled, Expired and Template keep ERPNext's own badge
		const is_expired = doc.end_of_life && doc.end_of_life < frappe.datetime.get_today();
		if (doc.disabled || is_expired || doc.has_variants) return original;

		const status = doc[STATUS_FIELD];
		if (status && COLORS[status]) {
			return [__(status), COLORS[status], `${STATUS_FIELD},=,${status}`];
		}

		return original;
	};
})();
