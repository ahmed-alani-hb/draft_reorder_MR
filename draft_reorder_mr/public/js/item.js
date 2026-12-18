// Copyright (c) 2026, Honey Bird and contributors
// For license information, please see license.txt

frappe.provide("draft_reorder_mr");

draft_reorder_mr.REORDER_STATUS_COLORS = { Critical: "red", Low: "yellow", OK: "green" };

// Live re-order status of the Item, shown as badges in the form dashboard: one per
// re-order row that is Critical or Low, or a single OK badge when every row is fine.
frappe.ui.form.on("Item", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.has_variants || !frm.doc.is_stock_item) return;

		const item_code = frm.doc.name;
		// a newer refresh supersedes this one, so its reply must not add a second set of badges
		const token = (frm.__reorder_status_token = (frm.__reorder_status_token || 0) + 1);

		frappe
			.call({
				method: "draft_reorder_mr.api.get_item_reorder_status",
				args: { item_code },
			})
			.then((r) => {
				const data = r.message;
				if (token !== frm.__reorder_status_token || frm.doc.name !== item_code) return;
				if (!data || !data.enabled) return;

				draft_reorder_mr.show_reorder_indicators(frm, data);
			});
	},
});

draft_reorder_mr.show_reorder_indicators = function (frm, data) {
	const colors = draft_reorder_mr.REORDER_STATUS_COLORS;
	const esc = frappe.utils.escape_html;
	const fmt = (value) => format_number(value, null, Number.isInteger(value) ? 0 : 3);

	const rows = data.rows || [];
	const at_risk = rows.filter((row) => row.status !== "OK");

	if (rows.length && !at_risk.length) {
		frm.dashboard.add_indicator(__("Re-order Status: {0}", [__("OK")]), colors.OK);
	}

	at_risk.forEach((row) => {
		const threshold =
			row.status === "Critical"
				? `${__("Critical Level")} ${fmt(row.critical_level)}`
				: `${__("Low Level")} ${fmt(row.low_level)}`;

		frm.dashboard.add_indicator(
			`${__(row.status)}: ${esc(row.check_warehouse)} · ${__("Projected")} ${fmt(
				row.projected_qty
			)} / ${threshold}`,
			colors[row.status] || "gray"
		);
	});

	(data.pending_material_requests || []).forEach((mr) => {
		const link = `<a href="/app/material-request/${encodeURIComponent(mr.name)}">${esc(
			mr.name
		)}</a>`;
		const warehouse = mr.warehouse ? ` (${esc(mr.warehouse)})` : "";

		frm.dashboard.add_indicator(
			`${__("Draft re-order Material Request")}: ${link}${warehouse}`,
			"blue"
		);
	});
};
