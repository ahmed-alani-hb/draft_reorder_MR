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
