# Copyright (c) 2026, Honey Bird and contributors
# For license information, please see license.txt

"""Leave the Material Requests created from re-order levels in draft.

ERPNext creates them in ``erpnext.stock.reorder_item.create_material_request``,
which does ``mr.insert()`` followed by ``mr.submit()``. This module wraps that
function so the ``submit()`` step is skipped for those documents only, without
touching any other Material Request.
"""

import contextlib

import frappe
from frappe.utils import cint

DRAFT_FLAG = "draft_reorder_material_request"
DRAFT_SETTING = "custom_create_reorder_mr_as_draft"
SKIP_DUPLICATES_SETTING = "custom_skip_duplicate_reorder_mr"
REORDER_TAG_FIELD = "custom_created_from_reorder"

_UNSET = object()


def apply_patch(**kwargs):
	"""Point ``erpnext.stock.reorder_item.create_material_request`` at our wrapper.

	Installed through the ``before_job`` and ``before_request`` hooks, so it runs
	for the scheduled re-order job as well as for any request. Accepts (and
	ignores) keyword arguments because ``before_job`` passes the job details.
	"""
	import erpnext.stock.reorder_item as reorder_module

	current = reorder_module.create_material_request
	if getattr(current, "is_draft_reorder_wrapper", False):
		return

	create_material_request.original_create_material_request = current
	reorder_module.create_material_request = create_material_request


def create_material_request(material_requests):
	"""Wrapper around ERPNext's ``create_material_request``.

	Falls through to the original implementation whenever the feature is switched
	off in Stock Settings, so disabling the checkbox restores stock behaviour.
	Either way, the re-order status badges of the handled items are refreshed
	afterwards.
	"""
	from draft_reorder_mr.reorder_status import refresh_after_reorder

	original = create_material_request.original_create_material_request

	if not is_enabled(DRAFT_SETTING):
		result = original(material_requests)
		refresh_after_reorder(material_requests)
		return result

	if is_enabled(SKIP_DUPLICATES_SETTING):
		material_requests = remove_items_with_pending_request(material_requests)
		if not has_items(material_requests):
			return []

	with material_request_submit_disabled():
		frappe.flags[DRAFT_FLAG] = True
		try:
			result = original(material_requests)
		finally:
			frappe.flags[DRAFT_FLAG] = False

	refresh_after_reorder(material_requests)

	return result


create_material_request.is_draft_reorder_wrapper = True
create_material_request.original_create_material_request = None


@contextlib.contextmanager
def material_request_submit_disabled():
	"""Make ``MaterialRequest.submit()`` a no-op for the duration of the re-order run.

	The class attribute is restored afterwards: ``Document.submit`` is whitelisted
	by function identity, so a permanent replacement would break the whitelisted
	API for Material Request.
	"""
	from erpnext.stock.doctype.material_request.material_request import MaterialRequest

	inherited_submit = MaterialRequest.submit

	def submit(self, *args, **kwargs):
		if frappe.flags.get(DRAFT_FLAG):
			# created by the re-order job: keep it in draft for review
			return self

		return inherited_submit(self, *args, **kwargs)

	own_submit = MaterialRequest.__dict__.get("submit", _UNSET)
	MaterialRequest.submit = submit
	try:
		yield
	finally:
		if own_submit is _UNSET:
			del MaterialRequest.submit
		else:
			MaterialRequest.submit = own_submit


def is_enabled(fieldname):
	"""Read a checkbox from Stock Settings, treating "never saved" as enabled.

	Both settings ship with a default of 1, but a Single doctype has no stored
	value until the document is saved. The field itself is missing until the app
	is installed or migrated, which must not break the re-order job either.
	"""
	if not frappe.get_meta("Stock Settings").has_field(fieldname):
		return True

	value = get_stored_setting(fieldname)

	return True if value is None else bool(cint(value))


def get_stored_setting(fieldname):
	"""Raw stored value of a Stock Settings field, or None if it was never saved.

	``frappe.db.get_single_value`` cannot tell the two apart: it casts a missing
	Check value to 0.
	"""
	rows = frappe.db.sql(
		"select value from `tabSingles` where doctype = 'Stock Settings' and field = %s",
		(fieldname,),
	)

	return rows[0][0] if rows else None


def remove_items_with_pending_request(material_requests):
	"""Drop item / warehouse rows that already have a pending draft re-order request.

	A draft Material Request does not update ``Bin.indented_qty``, so the projected
	qty stays below the re-order level and the next run would create a duplicate.
	"""
	pending = get_pending_reorder_keys()
	if not pending:
		return material_requests

	filtered = {}
	skipped = 0

	for request_type, companies in material_requests.items():
		filtered[request_type] = {}

		for company, items in companies.items():
			remaining = [d for d in items if (d.get("item_code"), d.get("warehouse")) not in pending]
			skipped += len(items) - len(remaining)
			filtered[request_type][company] = remaining

	if skipped:
		frappe.logger("draft_reorder_mr").info(
			f"Skipped {skipped} re-order row(s) that already have a pending draft Material Request"
		)

	return filtered


def get_pending_reorder_keys():
	"""(item_code, warehouse) pairs sitting on a draft Material Request from re-order."""
	if not frappe.get_meta("Material Request").has_field(REORDER_TAG_FIELD):
		return set()

	material_request = frappe.qb.DocType("Material Request")
	material_request_item = frappe.qb.DocType("Material Request Item")

	rows = (
		frappe.qb.from_(material_request_item)
		.inner_join(material_request)
		.on(material_request_item.parent == material_request.name)
		.select(material_request_item.item_code, material_request_item.warehouse)
		.where((material_request.docstatus == 0) & (material_request[REORDER_TAG_FIELD] == 1))
	).run(as_dict=True)

	return {(row.item_code, row.warehouse) for row in rows}


def has_items(material_requests):
	return any(items for companies in material_requests.values() for items in companies.values())
