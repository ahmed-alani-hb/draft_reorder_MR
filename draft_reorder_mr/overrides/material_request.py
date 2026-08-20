# Copyright (c) 2026, Honey Bird and contributors
# For license information, please see license.txt

import frappe

from draft_reorder_mr.overrides.reorder_item import DRAFT_FLAG, REORDER_TAG_FIELD


def tag_reorder_material_request(doc, method=None):
	"""Mark the Material Requests raised by the re-order job.

	The tag is what lets a later run recognise a pending draft and skip the item
	instead of raising the same request again.
	"""
	if frappe.flags.get(DRAFT_FLAG):
		doc.set(REORDER_TAG_FIELD, 1)
