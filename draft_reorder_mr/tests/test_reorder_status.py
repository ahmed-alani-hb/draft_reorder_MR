# Copyright (c) 2026, Honey Bird and contributors
# For license information, please see license.txt

from unittest.mock import patch

import erpnext
import frappe
from erpnext.stock.utils import get_or_make_bin
from frappe.tests.utils import FrappeTestCase

from draft_reorder_mr.api import get_item_reorder_status
from draft_reorder_mr.install import set_default_settings, setup_custom_fields
from draft_reorder_mr.overrides.reorder_item import REORDER_TAG_FIELD, get_stored_setting
from draft_reorder_mr.reorder_status import (
	CRITICAL,
	CRITICAL_LEVEL_FIELD,
	LOW,
	LOW_LEVEL_FIELD,
	OK,
	SHOW_SETTING,
	STATUS_FIELD,
	classify,
	compute_statuses,
	is_enabled,
	update_reorder_status,
	worst,
)

ITEM_CODE = "_Test Reorder Status Item"
TEMPLATE_CODE = "_Test Reorder Status Template"
ATTRIBUTE = "_Test Reorder Status Size"
STATUS_WAREHOUSE_NAME = "_Test Reorder Status WH"


class TestClassify(FrappeTestCase):
	def test_critical_at_or_below_critical_level(self):
		self.assertEqual(
			classify(5, reorder_level=10, critical_level=5, low_level=20, reorder_qty=5), CRITICAL
		)
		self.assertEqual(
			classify(-1, reorder_level=10, critical_level=5, low_level=20, reorder_qty=5), CRITICAL
		)

	def test_low_between_critical_and_low_level(self):
		self.assertEqual(classify(5.01, reorder_level=10, critical_level=5, low_level=20, reorder_qty=5), LOW)
		self.assertEqual(classify(20, reorder_level=10, critical_level=5, low_level=20, reorder_qty=5), LOW)

	def test_ok_above_low_level(self):
		self.assertEqual(classify(20.01, reorder_level=10, critical_level=5, low_level=20, reorder_qty=5), OK)

	def test_blank_critical_level_falls_back_to_reorder_level(self):
		self.assertEqual(classify(10, reorder_level=10, low_level=20, reorder_qty=5), CRITICAL)
		self.assertEqual(classify(10.01, reorder_level=10, low_level=20, reorder_qty=5), LOW)

	def test_blank_low_level_means_no_low_band(self):
		self.assertEqual(classify(10, reorder_level=10, reorder_qty=5), CRITICAL)
		self.assertEqual(classify(10.01, reorder_level=10, reorder_qty=5), OK)

	def test_reorder_qty_only_is_critical_at_zero_like_the_reorder_job(self):
		self.assertEqual(classify(0, reorder_qty=5), CRITICAL)
		self.assertEqual(classify(1, reorder_qty=5), OK)

	def test_row_without_any_level_has_no_status(self):
		self.assertIsNone(classify(0))

	def test_low_level_alone_still_gives_a_status(self):
		self.assertEqual(classify(0, low_level=5), CRITICAL)
		self.assertEqual(classify(3, low_level=5), LOW)
		self.assertEqual(classify(6, low_level=5), OK)

	def test_worst_status_wins(self):
		self.assertEqual(worst([OK, LOW, None]), LOW)
		self.assertEqual(worst([LOW, CRITICAL, OK]), CRITICAL)
		self.assertIsNone(worst([None]))


class TestReorderStatus(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_custom_fields()

		cls.company = erpnext.get_default_company() or frappe.db.get_value("Company", {}, "name")
		cls.warehouse = frappe.db.get_value(
			"Warehouse",
			{"company": cls.company, "is_group": 0, "disabled": 0, "parent_warehouse": ("is", "set")},
			"name",
		)
		cls.group_warehouse = frappe.db.get_value("Warehouse", cls.warehouse, "parent_warehouse")
		cls.item = create_item(ITEM_CODE)

	def setUp(self):
		frappe.db.set_single_value("Stock Settings", SHOW_SETTING, 1)

	def set_levels(self, item_code, rows, dont_update_variants=False):
		item = frappe.get_doc("Item", item_code)
		item.flags.dont_update_variants = dont_update_variants
		item.set("reorder_levels", [])
		for row in rows:
			item.append(
				"reorder_levels",
				{
					"warehouse": row.get("warehouse", self.warehouse),
					"warehouse_group": row.get("warehouse_group"),
					"material_request_type": row.get("material_request_type", "Purchase"),
					"warehouse_reorder_level": row.get("reorder_level", 10),
					"warehouse_reorder_qty": row.get("reorder_qty", 5),
					CRITICAL_LEVEL_FIELD: row.get("critical_level", 5),
					LOW_LEVEL_FIELD: row.get("low_level", 20),
				},
			)
		item.save()

		return item

	def set_projected_qty(self, item_code, qty, warehouse=None):
		bin_name = get_or_make_bin(item_code, warehouse or self.warehouse)
		frappe.db.set_value("Bin", bin_name, "projected_qty", qty)

	def stored_status(self, item_code=ITEM_CODE):
		return frappe.db.get_value("Item", item_code, STATUS_FIELD) or None

	def test_status_follows_projected_qty(self):
		self.set_levels(self.item, [{}])

		for qty, expected in ((0, CRITICAL), (5, CRITICAL), (6, LOW), (20, LOW), (21, OK)):
			self.set_projected_qty(self.item, qty)
			update_reorder_status([self.item])
			self.assertEqual(self.stored_status(), expected, f"projected qty {qty}")

	def test_saving_the_item_refreshes_the_status(self):
		self.set_projected_qty(self.item, 0)
		item = self.set_levels(self.item, [{}])

		self.assertEqual(self.stored_status(), CRITICAL)
		self.assertEqual(item.get(STATUS_FIELD), CRITICAL)

	def test_removing_the_rows_clears_the_status(self):
		self.set_projected_qty(self.item, 0)
		self.set_levels(self.item, [{}])
		self.set_levels(self.item, [])

		self.assertIsNone(self.stored_status())

	def test_worst_row_wins(self):
		self.set_projected_qty(self.item, 15)
		self.set_levels(
			self.item,
			[
				{"material_request_type": "Purchase", "critical_level": 5, "low_level": 10},
				{"material_request_type": "Transfer", "critical_level": 5, "low_level": 20},
			],
		)

		data = compute_statuses([self.item])[self.item]
		self.assertEqual([row.status for row in data.rows], [OK, LOW])
		self.assertEqual(data.status, LOW)

	def test_group_warehouse_rolls_up_child_bins(self):
		if not self.group_warehouse:
			self.skipTest("no group warehouse")

		self.set_projected_qty(self.item, 30)
		self.set_levels(self.item, [{"warehouse_group": self.group_warehouse}])

		row = compute_statuses([self.item])[self.item].rows[0]
		self.assertEqual(row.check_warehouse, self.group_warehouse)
		self.assertEqual(row.projected_qty, 30)
		self.assertEqual(row.status, OK)

	def test_disabled_warehouse_is_ignored(self):
		warehouse = create_warehouse(self.company, self.group_warehouse)
		self.set_projected_qty(self.item, 0, warehouse)
		frappe.db.set_value("Warehouse", warehouse, "disabled", 1)
		self.set_levels(self.item, [{"warehouse": warehouse, "warehouse_group": warehouse}])

		self.assertNotIn(self.item, compute_statuses([self.item]))
		self.assertIsNone(self.stored_status())

	def test_critical_level_above_low_level_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.set_levels(self.item, [{"critical_level": 30, "low_level": 20}])

	def test_disabled_item_has_no_status(self):
		self.set_projected_qty(self.item, 0)
		item = self.set_levels(self.item, [{}])
		self.assertEqual(self.stored_status(), CRITICAL)

		item.disabled = 1
		item.save()
		try:
			self.assertIsNone(self.stored_status())
		finally:
			item.reload()
			item.disabled = 0
			item.save()

	def test_switching_the_setting_off_clears_every_status(self):
		self.set_projected_qty(self.item, 0)
		self.set_levels(self.item, [{}])
		self.assertEqual(self.stored_status(), CRITICAL)

		frappe.db.set_single_value("Stock Settings", SHOW_SETTING, 0)
		update_reorder_status()

		self.assertIsNone(self.stored_status())
		self.assertFalse(frappe.db.count("Item", {STATUS_FIELD: ("is", "set")}))

	def test_full_refresh_does_not_touch_modified(self):
		self.set_projected_qty(self.item, 0)
		self.set_levels(self.item, [{}])
		modified = frappe.db.get_value("Item", self.item, "modified")

		self.set_projected_qty(self.item, 100)
		update_reorder_status()

		self.assertEqual(self.stored_status(), OK)
		self.assertEqual(frappe.db.get_value("Item", self.item, "modified"), modified)

	def test_variant_inherits_template_rows_and_template_has_no_status(self):
		template, variant = create_template_and_variant()
		self.set_projected_qty(variant, 0)
		frappe.db.delete("Item Reorder", {"parent": variant})
		self.set_levels(template, [{}], dont_update_variants=True)

		# the variant has no rows of its own, so the status must come from the template's
		self.assertFalse(frappe.get_all("Item Reorder", filters={"parent": variant}))
		update_reorder_status([variant])

		self.assertEqual(self.stored_status(variant), CRITICAL)
		self.assertIsNone(self.stored_status(template))

	def test_new_variant_gets_critical_and_low_levels_from_template(self):
		# ERPNext copies the whole re-order row, custom columns included, when
		# reorder_levels is a Variant Field (the default after the setup wizard)
		from erpnext.controllers.item_variant import create_variant

		template, _variant = create_template_and_variant()
		self.set_levels(template, [{"critical_level": 3, "low_level": 30}])

		new_variant = create_variant(template, {ATTRIBUTE: "Large"})
		new_variant.insert()

		self.assertEqual(len(new_variant.reorder_levels), 1)
		self.assertEqual(new_variant.reorder_levels[0].get(CRITICAL_LEVEL_FIELD), 3)
		self.assertEqual(new_variant.reorder_levels[0].get(LOW_LEVEL_FIELD), 30)

	def test_never_saved_setting_counts_as_on(self):
		frappe.db.delete("Singles", {"doctype": "Stock Settings", "field": SHOW_SETTING})
		self.assertTrue(is_enabled())

		set_default_settings()
		self.assertEqual(get_stored_setting(SHOW_SETTING), "1")

	def test_unticked_setting_counts_as_off(self):
		frappe.db.set_single_value("Stock Settings", SHOW_SETTING, 0)
		self.assertFalse(is_enabled())

	def test_low_level_at_or_below_reorder_level_is_refused_when_critical_is_blank(self):
		with self.assertRaises(frappe.ValidationError):
			self.set_levels(self.item, [{"reorder_level": 10, "critical_level": 0, "low_level": 10}])

	def test_changing_the_setting_queues_a_full_refresh(self):
		with patch("draft_reorder_mr.reorder_status.enqueue_full_refresh") as enqueue:
			settings = frappe.get_doc("Stock Settings")
			settings.set(SHOW_SETTING, 0)
			settings.save()

		enqueue.assert_called_once()

	def test_form_api_lists_rows_and_pending_draft(self):
		self.set_projected_qty(self.item, 0)
		self.set_levels(self.item, [{}])
		material_request = create_reorder_draft(self.company, self.item, self.warehouse)

		data = get_item_reorder_status(self.item)

		self.assertTrue(data["enabled"])
		self.assertEqual(data["status"], CRITICAL)
		self.assertEqual(data["rows"][0].status, CRITICAL)
		self.assertIn(material_request, [mr.name for mr in data["pending_material_requests"]])


def create_item(item_code, **kwargs):
	if frappe.db.exists("Item", item_code):
		return item_code

	return (
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": item_code,
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 1,
				**kwargs,
			}
		)
		.insert()
		.name
	)


def create_template_and_variant():
	from erpnext.controllers.item_variant import create_variant

	if not frappe.db.exists("Item Attribute", ATTRIBUTE):
		frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": ATTRIBUTE,
				"item_attribute_values": [
					{"attribute_value": "Small", "abbr": "S"},
					{"attribute_value": "Large", "abbr": "L"},
				],
			}
		).insert()

	template = create_item(TEMPLATE_CODE, has_variants=1, attributes=[{"attribute": ATTRIBUTE}])

	variant = frappe.db.get_value("Item", {"variant_of": template}, "name")
	if not variant:
		variant = create_variant(template, {ATTRIBUTE: "Small"}).insert().name

	return template, variant


def create_warehouse(company, parent_warehouse):
	name = frappe.db.get_value("Warehouse", {"warehouse_name": STATUS_WAREHOUSE_NAME, "company": company})
	if not name:
		name = (
			frappe.get_doc(
				{
					"doctype": "Warehouse",
					"warehouse_name": STATUS_WAREHOUSE_NAME,
					"company": company,
					"parent_warehouse": parent_warehouse,
				}
			)
			.insert()
			.name
		)

	frappe.db.set_value("Warehouse", name, "disabled", 0)

	return name


def create_reorder_draft(company, item_code, warehouse):
	material_request = frappe.new_doc("Material Request")
	material_request.company = company
	material_request.material_request_type = "Purchase"
	material_request.transaction_date = frappe.utils.nowdate()
	material_request.schedule_date = frappe.utils.nowdate()
	material_request.set(REORDER_TAG_FIELD, 1)
	material_request.append(
		"items",
		{
			"item_code": item_code,
			"warehouse": warehouse,
			"qty": 5,
			"schedule_date": frappe.utils.nowdate(),
		},
	)
	material_request.insert()

	return material_request.name
