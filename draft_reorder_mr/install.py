# Copyright (c) 2026, Honey Bird and contributors
# For license information, please see license.txt

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from draft_reorder_mr.overrides.reorder_item import (
	DRAFT_SETTING,
	REORDER_TAG_FIELD,
	SKIP_DUPLICATES_SETTING,
)

CUSTOM_FIELDS = {
	"Stock Settings": [
		{
			"fieldname": DRAFT_SETTING,
			"label": "Create Re-order Material Requests as Draft",
			"fieldtype": "Check",
			"insert_after": "auto_indent",
			"default": "1",
			"depends_on": "eval:doc.auto_indent",
			"description": (
				"Material Requests raised automatically from re-order levels are left in draft"
				" for review instead of being submitted."
			),
		},
		{
			"fieldname": SKIP_DUPLICATES_SETTING,
			"label": "Skip Items With a Pending Draft Re-order Material Request",
			"fieldtype": "Check",
			"insert_after": DRAFT_SETTING,
			"default": "1",
			"depends_on": f"eval:doc.auto_indent && doc.{DRAFT_SETTING}",
			"description": (
				"A draft Material Request does not reserve the requested qty, so without this"
				" the next re-order run raises the same request again."
			),
		},
	],
	"Material Request": [
		{
			"fieldname": REORDER_TAG_FIELD,
			"label": "Created From Re-order",
			"fieldtype": "Check",
			"insert_after": "material_request_type",
			"default": "0",
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"description": "Raised automatically because the projected qty fell to the re-order level.",
		},
	],
}


def after_install():
	setup_custom_fields()


def after_migrate():
	setup_custom_fields()


def setup_custom_fields():
	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	set_default_settings()


def set_default_settings():
	"""Store the defaults, a Single doctype holds no value until it is saved."""
	for fieldname in (DRAFT_SETTING, SKIP_DUPLICATES_SETTING):
		if frappe.db.get_single_value("Stock Settings", fieldname) is None:
			frappe.db.set_single_value("Stock Settings", fieldname, 1)


def before_uninstall():
	for doctype, fields in CUSTOM_FIELDS.items():
		for field in fields:
			frappe.delete_doc(
				"Custom Field", f"{doctype}-{field['fieldname']}", ignore_missing=True, force=True
			)

	frappe.clear_cache()
