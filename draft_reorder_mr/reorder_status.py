# Copyright (c) 2026, Honey Bird and contributors
# For license information, please see license.txt

"""Critical / Low / OK re-order indicators for Items.

Each Item Reorder row is checked against the same projected qty ERPNext's
re-order job uses (``erpnext.stock.reorder_item``): the Bin projected qty of the
row's warehouse group if it has one, otherwise of its warehouse, with child
warehouses rolled up into their parents.

- Critical: projected qty <= the row's Critical Level, or its Re-order Level when
  Critical Level is left at 0.
- Low: projected qty <= the row's Low Level (rows with Low Level 0 have no Low band).
- OK: anything above.

The item's status is the worst status across its rows. It is stored on
``Item.custom_reorder_status`` so the Item list can show it as a badge, filter
and group by it.
"""

import frappe
from frappe import _
from frappe.utils import flt, nowdate

STATUS_FIELD = "custom_reorder_status"
SHOW_SETTING = "custom_show_reorder_status"
CRITICAL_LEVEL_FIELD = "custom_critical_level"
LOW_LEVEL_FIELD = "custom_low_level"

CRITICAL = "Critical"
LOW = "Low"
OK = "OK"

# higher is worse
SEVERITY = {OK: 0, LOW: 1, CRITICAL: 2}

ITEM_FIELDS = ("name", "variant_of", "has_variants")
WRITE_BATCH_SIZE = 500


def classify(projected_qty, reorder_level=0, critical_level=0, low_level=0, reorder_qty=0):
	"""Return Critical, Low, OK, or None when the row has no levels at all.

	Float fields are stored as 0 when left blank, so 0 means "not set": a Critical
	Level of 0 falls back to the Re-order Level and a Low Level of 0 means the row
	has no Low band.
	"""
	projected_qty = flt(projected_qty)
	reorder_level = flt(reorder_level)
	critical_level = flt(critical_level)
	low_level = flt(low_level)

	if not (reorder_level or flt(reorder_qty) or critical_level or low_level):
		return None

	critical_threshold = critical_level or reorder_level

	if projected_qty <= critical_threshold:
		return CRITICAL

	if low_level and projected_qty <= low_level:
		return LOW

	return OK


def worst(statuses):
	statuses = [status for status in statuses if status]
	if not statuses:
		return None

	return max(statuses, key=SEVERITY.get)


def is_enabled():
	"""The Stock Settings checkbox, treating "never saved" (and "not installed yet") as on."""
	from draft_reorder_mr.overrides.reorder_item import is_enabled as is_setting_enabled

	return is_setting_enabled(SHOW_SETTING)


def compute_statuses(item_codes=None):
	"""Work out the re-order status of items.

	Returns ``{item_code: {"status": ..., "rows": [...]}}`` for every item that has
	re-order rows ERPNext would act on (enabled, stock item, not past end of life,
	not a template, including variants that inherit their template's rows). Items
	missing from the result have no status.
	"""
	from erpnext.stock.reorder_item import (
		get_item_warehouse_projected_qty,
		get_reorder_levels_for_variants,
	)

	if item_codes is not None:
		item_codes = list(set(item_codes))
		if not item_codes:
			return {}

	itemwise_rows = get_reorder_rows(item_codes)

	if item_codes is None:
		itemwise_rows = get_reorder_levels_for_variants(itemwise_rows)
	else:
		# ERPNext's helper scans every variant in the system, too much for one Item save
		itemwise_rows = add_template_rows_to_variants(itemwise_rows, item_codes)
		itemwise_rows = {code: rows for code, rows in itemwise_rows.items() if code in item_codes}

	# templates are skipped by the re-order job too
	itemwise_rows = {
		code: [row for row in rows if not row.has_variants] for code, rows in itemwise_rows.items()
	}
	itemwise_rows = {code: rows for code, rows in itemwise_rows.items() if rows}

	if not itemwise_rows:
		return {}

	projected = get_item_warehouse_projected_qty(itemwise_rows)
	enabled_warehouses = set(
		frappe.get_all(
			"Warehouse",
			filters={
				"disabled": 0,
				"name": ("in", list({row.warehouse for rows in itemwise_rows.values() for row in rows})),
			},
			pluck="name",
		)
	)

	result = {}
	for item_code, rows in itemwise_rows.items():
		row_details = []

		for row in rows:
			if row.warehouse not in enabled_warehouses:
				# the re-order job skips disabled warehouses
				continue

			check_warehouse = row.warehouse_group or row.warehouse
			# projected qty is 0 when there is no Bin, as in the re-order job
			projected_qty = flt(projected.get(item_code, {}).get(check_warehouse))

			status = classify(
				projected_qty,
				reorder_level=row.warehouse_reorder_level,
				critical_level=row.get(CRITICAL_LEVEL_FIELD),
				low_level=row.get(LOW_LEVEL_FIELD),
				reorder_qty=row.warehouse_reorder_qty,
			)
			if not status:
				continue

			row_details.append(
				frappe._dict(
					warehouse=row.warehouse,
					warehouse_group=row.warehouse_group,
					check_warehouse=check_warehouse,
					projected_qty=projected_qty,
					reorder_level=flt(row.warehouse_reorder_level),
					critical_level=flt(row.get(CRITICAL_LEVEL_FIELD)) or flt(row.warehouse_reorder_level),
					low_level=flt(row.get(LOW_LEVEL_FIELD)),
					status=status,
				)
			)

		if row_details:
			result[item_code] = frappe._dict(
				status=worst(row.status for row in row_details),
				rows=row_details,
			)

	return result


def eligible_item_query():
	"""Items the re-order job considers: enabled stock items not past their end of life."""
	item_table = frappe.qb.DocType("Item")

	return item_table, (
		(item_table.disabled == 0)
		& (item_table.is_stock_item == 1)
		& (
			(item_table.end_of_life.isnull())
			| (item_table.end_of_life > nowdate())
			| (item_table.end_of_life == "0000-00-00")
		)
	)


def add_template_rows_to_variants(itemwise_rows, item_codes):
	"""``get_reorder_levels_for_variants`` limited to the given items.

	A variant without re-order rows of its own uses its template's rows.
	"""
	item_table, eligible = eligible_item_query()

	variants = (
		frappe.qb.from_(item_table)
		.select(*[item_table[field] for field in ITEM_FIELDS])
		.where(eligible & item_table.variant_of.notnull() & item_table.name.isin(item_codes))
	).run(as_dict=True)

	for variant in variants:
		if not itemwise_rows.get(variant.name) and itemwise_rows.get(variant.variant_of):
			itemwise_rows[variant.name] = [
				frappe._dict(row, **variant) for row in itemwise_rows[variant.variant_of]
			]

	return itemwise_rows


def get_reorder_rows(item_codes=None):
	"""Item Reorder rows of eligible items, grouped by item, like ``get_items_for_reorder``.

	For a subset of items, the rows of their templates are fetched too, so variants
	without their own rows can inherit them.
	"""
	reorder_table = frappe.qb.DocType("Item Reorder")
	item_table, eligible = eligible_item_query()

	has_custom_levels = frappe.get_meta("Item Reorder").has_field(CRITICAL_LEVEL_FIELD)
	custom_columns = (
		[reorder_table[CRITICAL_LEVEL_FIELD], reorder_table[LOW_LEVEL_FIELD]] if has_custom_levels else []
	)

	query = (
		frappe.qb.from_(reorder_table)
		.inner_join(item_table)
		.on(reorder_table.parent == item_table.name)
		.select(
			reorder_table.warehouse,
			reorder_table.warehouse_group,
			reorder_table.material_request_type,
			reorder_table.warehouse_reorder_level,
			reorder_table.warehouse_reorder_qty,
			*custom_columns,
			*[item_table[field] for field in ITEM_FIELDS],
		)
		.where(
			(reorder_table.parenttype == "Item") & (reorder_table.parentfield == "reorder_levels") & eligible
		)
		.orderby(reorder_table.idx)
	)

	if item_codes is not None:
		templates = frappe.get_all(
			"Item",
			filters={"name": ("in", item_codes), "variant_of": ("is", "set")},
			pluck="variant_of",
		)
		query = query.where(item_table.name.isin(list(set(item_codes) | set(templates))))

	itemwise_rows = frappe._dict()
	for row in query.run(as_dict=True):
		itemwise_rows.setdefault(row.name, []).append(row)

	return itemwise_rows


def update_reorder_status(item_codes=None):
	"""Store the re-order status on Item, writing only the values that changed.

	Called hourly by the scheduler with no arguments (every item), and with item
	codes after an Item is saved or after a re-order run.
	"""
	if item_codes is not None:
		item_codes = list(set(item_codes))
		if not item_codes:
			return 0

	if not frappe.get_meta("Item").has_field(STATUS_FIELD):
		return 0

	if is_enabled():
		computed = {code: data.status for code, data in compute_statuses(item_codes).items()}
	else:
		computed = {}

	if item_codes is None:
		# every item that currently shows a badge, plus every item that should
		current = dict(
			frappe.get_all(
				"Item",
				filters={STATUS_FIELD: ("is", "set")},
				fields=["name", STATUS_FIELD],
				as_list=True,
			)
		)
	else:
		current = dict(
			frappe.get_all(
				"Item",
				filters={"name": ("in", item_codes)},
				fields=["name", STATUS_FIELD],
				as_list=True,
			)
		)

	changes = {}
	for item_code in set(current) | set(computed):
		new_status = computed.get(item_code) or ""
		if (current.get(item_code) or "") != new_status:
			changes.setdefault(new_status, []).append(item_code)

	write_statuses(changes)

	return sum(len(names) for names in changes.values())


def write_statuses(changes):
	"""Bulk write ``{status: [item_code, ...]}`` without touching ``modified``."""
	item_table = frappe.qb.DocType("Item")

	for status, names in changes.items():
		names = sorted(names)
		for start in range(0, len(names), WRITE_BATCH_SIZE):
			batch = names[start : start + WRITE_BATCH_SIZE]
			(
				frappe.qb.update(item_table)
				.set(item_table[STATUS_FIELD], status or None)
				.where(item_table.name.isin(batch))
			).run()


def get_pending_reorder_material_requests(item_code):
	"""Draft Material Requests raised by the re-order job that include this item.

	Read with the current user's permissions, so only requests they may open are listed.
	"""
	from draft_reorder_mr.overrides.reorder_item import REORDER_TAG_FIELD

	if not frappe.get_meta("Material Request").has_field(REORDER_TAG_FIELD):
		return []

	if not frappe.has_permission("Material Request", "read"):
		return []

	return frappe.get_list(
		"Material Request",
		filters=[
			["Material Request", "docstatus", "=", 0],
			["Material Request", REORDER_TAG_FIELD, "=", 1],
			["Material Request Item", "item_code", "=", item_code],
		],
		fields=["name", "`tabMaterial Request Item`.warehouse as warehouse"],
		order_by="`tabMaterial Request`.name asc",
		distinct=True,
	)


# Document events
# ---------------


def validate_item_levels(doc, method=None):
	"""Low Level, when set, must be above the row's Critical threshold.

	The threshold is the Critical Level, or the Re-order Level when Critical Level
	is 0. A Low Level at or below it could never show a Low badge.
	"""
	for row in doc.get("reorder_levels") or []:
		critical_level = flt(row.get(CRITICAL_LEVEL_FIELD))
		low_level = flt(row.get(LOW_LEVEL_FIELD))

		if not low_level:
			continue

		if critical_level and critical_level > low_level:
			frappe.throw(
				_("Row #{0}: Critical Level ({1}) cannot be greater than Low Level ({2}).").format(
					row.idx, frappe.bold(critical_level), frappe.bold(low_level)
				),
				title=_("Invalid Re-order Levels"),
			)

		reorder_level = flt(row.get("warehouse_reorder_level"))
		if not critical_level and reorder_level >= low_level:
			frappe.throw(
				_(
					"Row #{0}: Low Level ({1}) must be above the Re-order Level ({2}), which is used as"
					" the Critical Level while Critical Level is 0."
				).format(row.idx, frappe.bold(low_level), frappe.bold(reorder_level)),
				title=_("Invalid Re-order Levels"),
			)


def on_item_update(doc, method=None):
	"""Refresh the status of a saved Item, and of its variants when it is a template."""
	item_codes = [doc.name]
	if doc.get("has_variants"):
		item_codes += frappe.get_all("Item", filters={"variant_of": doc.name}, pluck="name")

	update_reorder_status(item_codes)

	# keep the document returned to the form in step with the database
	if frappe.get_meta("Item").has_field(STATUS_FIELD):
		doc.set(STATUS_FIELD, frappe.db.get_value("Item", doc.name, STATUS_FIELD))


def refresh_after_reorder(material_requests):
	"""Refresh the items handled by a re-order run once its Material Requests are committed.

	Runs as a separate job: writing to Item inside the re-order transaction could
	deadlock and take the new Material Requests down with it. Never lets an error escape.
	"""
	try:
		item_codes = sorted(
			{
				row.get("item_code")
				for companies in (material_requests or {}).values()
				for items in companies.values()
				for row in items
				if row.get("item_code")
			}
		)
		if item_codes:
			frappe.enqueue(
				"draft_reorder_mr.reorder_status.update_reorder_status",
				item_codes=item_codes,
				enqueue_after_commit=True,
			)
	except Exception:
		frappe.log_error(title="Draft Reorder MR: could not queue the re-order status refresh")


def on_stock_settings_update(doc, method=None):
	"""Apply the Show Re-order Indicators checkbox to the Item list without waiting an hour."""
	if doc.has_value_changed(SHOW_SETTING):
		enqueue_full_refresh()


def enqueue_full_refresh():
	"""Refresh every Item in the background. Logs and moves on if the job queue is unreachable."""
	try:
		frappe.enqueue(
			"draft_reorder_mr.reorder_status.update_reorder_status",
			queue="long",
			job_id="draft_reorder_mr:update_reorder_status",
			deduplicate=True,
			enqueue_after_commit=True,
		)
	except Exception:
		# e.g. redis_queue is down during install or migrate; the hourly job catches up
		frappe.log_error(title="Draft Reorder MR: could not queue the re-order status refresh")
