app_name = "draft_reorder_mr"
app_title = "Draft Reorder MR"
app_publisher = "Honey Bird"
app_description = "Create the Material Requests raised from re-order levels as drafts"
app_email = "admin@honey-bird.net"
app_license = "mit"

required_apps = ["erpnext"]

# Installation
# ------------

after_install = "draft_reorder_mr.install.after_install"
after_migrate = "draft_reorder_mr.install.after_migrate"
before_uninstall = "draft_reorder_mr.install.before_uninstall"

# Patch ERPNext's re-order routine for every request and every background job
# (the re-order check itself runs as a scheduled background job).
# ---------------------------------------------------------------------------

before_request = ["draft_reorder_mr.overrides.reorder_item.apply_patch"]
before_job = ["draft_reorder_mr.overrides.reorder_item.apply_patch"]

# Document Events
# ---------------

doc_events = {
	"Material Request": {
		"before_insert": "draft_reorder_mr.overrides.material_request.tag_reorder_material_request",
	},
	"Item": {
		"validate": "draft_reorder_mr.reorder_status.validate_item_levels",
		"on_update": "draft_reorder_mr.reorder_status.on_item_update",
	},
	"Stock Settings": {
		"on_update": "draft_reorder_mr.reorder_status.on_stock_settings_update",
	},
}

# Re-order status badges (Critical / Low / OK) on Item
# ----------------------------------------------------

doctype_js = {"Item": "public/js/item.js"}
doctype_list_js = {"Item": "public/js/item_list.js"}

# Stock moves update Bin without firing document events, so the stored status is
# refreshed on a schedule. The Item form always shows live values.
scheduler_events = {
	"hourly": ["draft_reorder_mr.reorder_status.update_reorder_status"],
}
