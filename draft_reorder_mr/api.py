# Copyright (c) 2026, Honey Bird and contributors
# For license information, please see license.txt

import frappe

from draft_reorder_mr.overrides.reorder_item import apply_patch


@frappe.whitelist()
def run_reorder_now():
	"""Run ERPNext's re-order check right now and return the Material Requests it created.

	Useful for testing: ``bench execute`` and ``bench console`` do not fire the
	``before_job`` / ``before_request`` hooks that install the patch, so this
	applies it first.
	"""
	frappe.only_for("System Manager")

	from erpnext.stock import reorder_item as reorder_module

	apply_patch()

	return [mr.name for mr in reorder_module.reorder_item() or []]


@frappe.whitelist()
def get_item_reorder_status(item_code):
	"""Live re-order status of one Item, per re-order row, for the Item form."""
	from draft_reorder_mr.reorder_status import (
		compute_statuses,
		get_pending_reorder_material_requests,
		is_enabled,
	)

	frappe.has_permission("Item", "read", item_code, throw=True)

	if not is_enabled():
		return {"enabled": False}

	data = compute_statuses([item_code]).get(item_code) or {}

	return {
		"enabled": True,
		"status": data.get("status"),
		"rows": data.get("rows") or [],
		"pending_material_requests": get_pending_reorder_material_requests(item_code),
	}


@frappe.whitelist(methods=["POST"])
def refresh_reorder_status():
	"""Recompute the stored re-order status of every Item. Returns how many changed."""
	frappe.only_for(("System Manager", "Stock Manager"))

	from draft_reorder_mr.reorder_status import update_reorder_status

	return update_reorder_status()
