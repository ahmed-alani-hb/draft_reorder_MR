# Copyright (c) 2026, Honey Bird and contributors
# For license information, please see license.txt

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

from draft_reorder_mr.overrides.reorder_item import (
	DRAFT_SETTING,
	REORDER_TAG_FIELD,
	SKIP_DUPLICATES_SETTING,
	get_stored_setting,
)
from draft_reorder_mr.reorder_status import (
	CRITICAL,
	CRITICAL_LEVEL_FIELD,
	LOW,
	LOW_LEVEL_FIELD,
	OK,
	SHOW_SETTING,
	STATUS_FIELD,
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
		{
			"fieldname": SHOW_SETTING,
			"label": "Show Re-order Indicators on Items",
			"fieldtype": "Check",
			"insert_after": SKIP_DUPLICATES_SETTING,
			"default": "1",
			"description": (
				"Show a Critical (red), Low (yellow) or OK (green) badge on Items, based on the"
				" Critical Level and Low Level of their re-order rows. Refreshed hourly and when"
				" an Item is saved."
			),
		},
	],
	"Item": [
		{
			"fieldname": STATUS_FIELD,
			"label": "Re-order Status",
			"fieldtype": "Select",
			"options": f"\n{CRITICAL}\n{LOW}\n{OK}",
			"insert_after": "reorder_levels",
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
			"report_hide": 0,
			"in_standard_filter": 1,
			"allow_on_submit": 0,
			"description": (
				"Worst status across the re-order rows: Critical when projected qty is at or below"
				" the Critical Level, Low at or below the Low Level, otherwise OK."
			),
		},
	],
	"Item Reorder": [
		{
			"fieldname": CRITICAL_LEVEL_FIELD,
			"label": "Critical Level",
			"fieldtype": "Float",
			"insert_after": "warehouse_reorder_qty",
			"in_list_view": 1,
			"columns": 1,
			"description": "Red badge at or below this projected qty. Leave 0 to use the Re-order Level.",
		},
		{
			"fieldname": LOW_LEVEL_FIELD,
			"label": "Low Level",
			"fieldtype": "Float",
			"insert_after": CRITICAL_LEVEL_FIELD,
			"in_list_view": 1,
			"columns": 1,
			"description": "Yellow badge at or below this projected qty. Leave 0 for no Low badge.",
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


# Narrow "Check Availability in Warehouse" (3 columns by default) so the Critical Level
# and Low Level columns fit in the Item's re-order table.
PROPERTY_SETTERS = [
	{
		"doctype": "Item Reorder",
		"fieldname": "warehouse_group",
		"property": "columns",
		"value": "2",
		"property_type": "Int",
	},
]

DEFAULT_SETTINGS = {
	DRAFT_SETTING: 1,
	SKIP_DUPLICATES_SETTING: 1,
	SHOW_SETTING: 1,
}


def after_install():
	setup_custom_fields()
	enqueue_status_refresh()


def after_migrate():
	setup_custom_fields()
	enqueue_status_refresh()


def setup_custom_fields():
	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True)
	setup_property_setters()
	set_default_settings()


def setup_property_setters():
	"""Create the property setters once, leaving any later customisation of them alone."""
	for setter in PROPERTY_SETTERS:
		if frappe.db.exists(
			"Property Setter",
			{
				"doc_type": setter["doctype"],
				"field_name": setter["fieldname"],
				"property": setter["property"],
			},
		):
			continue

		make_property_setter(
			setter["doctype"],
			setter["fieldname"],
			setter["property"],
			setter["value"],
			setter["property_type"],
			validate_fields_for_doctype=False,
		)


def set_default_settings():
	"""Store the defaults, a Single doctype holds no value until it is saved."""
	for fieldname, value in DEFAULT_SETTINGS.items():
		if get_stored_setting(fieldname) is None:
			frappe.db.set_single_value("Stock Settings", fieldname, value)


def enqueue_status_refresh():
	"""Fill the Item re-order status in the background, a large catalogue can take a while."""
	from draft_reorder_mr.reorder_status import enqueue_full_refresh

	enqueue_full_refresh()


def before_uninstall():
	for doctype, fields in CUSTOM_FIELDS.items():
		for field in fields:
			frappe.delete_doc(
				"Custom Field", f"{doctype}-{field['fieldname']}", ignore_missing=True, force=True
			)

	for setter in PROPERTY_SETTERS:
		# only ours: a value someone changed afterwards is theirs to keep
		frappe.db.delete(
			"Property Setter",
			{
				"doc_type": setter["doctype"],
				"field_name": setter["fieldname"],
				"property": setter["property"],
				"value": setter["value"],
			},
		)

	frappe.clear_cache()
