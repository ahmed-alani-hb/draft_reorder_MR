# Copyright (c) 2026, Honey Bird and contributors
# For license information, please see license.txt

import erpnext
import erpnext.stock.reorder_item as reorder_module
import frappe
from erpnext.stock.doctype.material_request.material_request import MaterialRequest
from frappe.tests.utils import FrappeTestCase

from draft_reorder_mr.install import setup_custom_fields
from draft_reorder_mr.overrides.reorder_item import (
	DRAFT_SETTING,
	REORDER_TAG_FIELD,
	SKIP_DUPLICATES_SETTING,
	apply_patch,
	material_request_submit_disabled,
)

ITEM_CODE = "_Test Draft Reorder Item"


class TestDraftReorderMR(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_custom_fields()
		apply_patch()

		cls.company = erpnext.get_default_company() or frappe.db.get_value("Company", {}, "name")
		cls.warehouse = frappe.db.get_value(
			"Warehouse", {"company": cls.company, "is_group": 0, "disabled": 0}, "name"
		)
		cls.item = create_test_item()

	def setUp(self):
		set_setting(DRAFT_SETTING, 1)
		set_setting(SKIP_DUPLICATES_SETTING, 1)
		delete_pending_reorder_drafts(self.item)

	def test_material_request_is_created_as_draft(self):
		material_request = self.run_reorder()

		self.assertEqual(material_request.docstatus, 0)
		self.assertEqual(material_request.status, "Draft")
		self.assertEqual(material_request.get(REORDER_TAG_FIELD), 1)
		self.assertEqual(material_request.items[0].item_code, self.item)

	def test_second_run_skips_item_with_a_pending_draft(self):
		self.run_reorder()

		self.assertEqual(reorder_module.create_material_request(self.build_payload()), [])

	def test_duplicate_check_can_be_switched_off(self):
		first = self.run_reorder()
		set_setting(SKIP_DUPLICATES_SETTING, 0)
		second = self.run_reorder()

		self.assertNotEqual(first.name, second.name)
		self.assertEqual(second.docstatus, 0)

	def test_material_request_is_submitted_when_setting_is_off(self):
		set_setting(DRAFT_SETTING, 0)
		material_request = self.run_reorder()

		self.assertEqual(material_request.docstatus, 1)

	def test_patch_is_idempotent(self):
		apply_patch()
		wrapper = reorder_module.create_material_request
		apply_patch()

		self.assertIs(reorder_module.create_material_request, wrapper)
		self.assertFalse(getattr(wrapper.original_create_material_request, "is_draft_reorder_wrapper", False))

	def test_submit_is_restored_after_the_run(self):
		self.run_reorder()
		self.assertNotIn("submit", MaterialRequest.__dict__)

		with material_request_submit_disabled():
			self.assertIn("submit", MaterialRequest.__dict__)

		self.assertNotIn("submit", MaterialRequest.__dict__)

	def test_manual_material_request_is_still_submitted(self):
		material_request = frappe.new_doc("Material Request")
		material_request.company = self.company
		material_request.material_request_type = "Purchase"
		material_request.transaction_date = frappe.utils.nowdate()
		material_request.schedule_date = frappe.utils.nowdate()
		material_request.append(
			"items",
			{
				"item_code": self.item,
				"warehouse": self.warehouse,
				"qty": 5,
				"schedule_date": frappe.utils.nowdate(),
			},
		)
		material_request.insert()
		material_request.submit()

		self.assertEqual(material_request.docstatus, 1)
		self.assertFalse(material_request.get(REORDER_TAG_FIELD))

	def run_reorder(self):
		material_requests = reorder_module.create_material_request(self.build_payload())
		self.assertEqual(len(material_requests), 1)

		return material_requests[0]

	def build_payload(self, reorder_qty=10):
		item = frappe.get_doc("Item", self.item)

		return {
			"Purchase": {
				self.company: [
					{
						"item_code": self.item,
						"warehouse": self.warehouse,
						"reorder_qty": reorder_qty,
						"item_details": frappe._dict(
							{
								"item_code": item.name,
								"name": item.name,
								"item_name": item.item_name,
								"item_group": item.item_group,
								"brand": item.brand,
								"description": item.description,
								"stock_uom": item.stock_uom,
								"purchase_uom": item.purchase_uom,
								"lead_time_days": item.lead_time_days,
							}
						),
					}
				]
			}
		}


def create_test_item():
	if frappe.db.exists("Item", ITEM_CODE):
		return ITEM_CODE

	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": ITEM_CODE,
			"item_name": ITEM_CODE,
			"item_group": "All Item Groups",
			"stock_uom": "Nos",
			"is_stock_item": 1,
		}
	).insert()

	return item.name


def set_setting(fieldname, value):
	frappe.db.set_single_value("Stock Settings", fieldname, value)


def delete_pending_reorder_drafts(item_code):
	"""Drafts left by an earlier test would make the duplicate check skip the item."""
	names = frappe.get_all(
		"Material Request Item",
		filters={"item_code": item_code, "docstatus": 0, "parenttype": "Material Request"},
		pluck="parent",
		distinct=True,
	)
	for name in names:
		frappe.delete_doc("Material Request", name, force=True)
