## Draft Reorder MR

Custom app for **ERPNext v15**: the Material Requests that ERPNext raises automatically from
re-order levels are left in **draft** instead of being submitted, so a buyer or stock manager
reviews them first. Items also get a Critical / Low / OK [re-order badge](#re-order-indicators).

### Install

```bash
cd ~/frappe-bench
bench get-app draft_reorder_mr https://github.com/ahmed-alani-hb/draft_reorder_MR
bench --site your-site.local install-app draft_reorder_mr
bench restart
```

Upgrade with `bench update --apps draft_reorder_mr` (or `git pull` + `bench --site your-site.local migrate`).

### Settings

Three checkboxes are added to **Stock Settings**, next to *Raise Material Request when stock reaches
re-order level*, all on by default:

| Setting | Effect |
| --- | --- |
| Create Re-order Material Requests as Draft | Auto re-order Material Requests stay at docstatus 0. Untick to get stock ERPNext behaviour back. |
| Skip Items With a Pending Draft Re-order Material Request | Item / warehouse combinations that already have an unsubmitted re-order Material Request are skipped on the next run. |
| Show Re-order Indicators on Items | Critical / Low / OK badges on Items, see [Re-order indicators](#re-order-indicators). |

The second setting matters because a **draft Material Request does not reserve the requested qty**
(`Bin.indented_qty` is only written by `MaterialRequest.on_submit`). Without it, every scheduled run
would raise the same request again for as long as the draft sits unsubmitted.

Material Requests created this way carry a read-only **Created From Re-order** checkbox, which is
also what the duplicate check looks at. It is set only for the automatic re-order path — Material
Requests you create by hand are untouched and submit normally.

### How it works

ERPNext creates re-order requests in `erpnext/stock/reorder_item.py`:

```python
mr.insert()
mr.submit()
```

`draft_reorder_mr` wraps `erpnext.stock.reorder_item.create_material_request` and, while that call
runs, replaces `MaterialRequest.submit` with a no-op, restoring it immediately afterwards. Nothing
in ERPNext is forked or copied: item selection, qty calculation, UOM conversion, the re-order
notification e-mail and the error report all stay in core.

The wrapper is installed by the `before_request` and `before_job` hooks, so it covers both the
scheduled job (`erpnext.stock.reorder_item.reorder_item`, part of `daily_maintenance`) and anything
that triggers a re-order from a request.

### Re-order indicators

Items get a coloured **Re-order Status** badge, worked out from the projected qty ERPNext's re-order
job looks at (the row's *Check Availability in Warehouse* group, child warehouses included):

| Badge | Shows when projected qty is… |
| --- | --- |
| 🔴 **Critical** | at or below the row's **Critical Level** |
| 🟡 **Low** | at or below the row's **Low Level** |
| 🟢 **OK** | above both |

**Critical Level** and **Low Level** are two new columns in the Item's *Reorder level based on
Warehouse* table, set per warehouse row:

- Critical Level left at 0 uses the row's Re-order Level, so red means "a Material Request is due".
- Low Level left at 0 means the row has no yellow band: it goes from green straight to red.
- When Low Level is set it must be above the Critical Level, or above the Re-order Level while
  Critical Level is 0, otherwise the Item cannot be saved (the yellow band could never show).
- Variants with no re-order rows of their own use their template's rows, as ERPNext's re-order job
  does. When ERPNext copies the template's rows to its variants, both levels are copied too.

The Item's badge is the worst of its rows. Items without re-order rows, disabled, non-stock and
expired items, templates, and rows on disabled warehouses get no badge.

Where it shows:

- **Item list**: a badge on each row (Disabled, Expired and Template keep ERPNext's own badge).
  Click it to filter by that status. *Re-order Status* is also a standard filter, so it works in
  the sidebar group-by, Number Cards, Kanban and reports.
- **Item form**: one badge per warehouse row that is Critical or Low, with its projected qty and
  threshold, or a single OK badge. These are computed live when the form opens. A blue badge links
  to any draft re-order Material Request already raised for the item. A draft does not reserve qty
  (see above), so the item stays red until that request is submitted.

The list badge is stored on the Item and refreshed every hour, when an Item is saved, and after
each re-order run. Stock moves do not fire any hook ERPNext would let us use, so the list can be up
to an hour behind the form. Refresh every Item at once with:

```bash
bench --site your-site.local execute draft_reorder_mr.reorder_status.update_reorder_status
```

Turn the badges off with *Show Re-order Indicators on Items* in **Stock Settings**: saving the
setting queues a refresh that clears (or, when ticked again, fills) the stored statuses. The scheduler must be enabled
(`bench --site your-site.local enable-scheduler`).

### Testing it on a site

`bench execute` and `bench console` do not fire those hooks, so use the helper, which applies the
patch and then runs the same re-order check as the scheduler:

```bash
bench --site your-site.local execute draft_reorder_mr.api.run_reorder_now
```

It returns the names of the Material Requests it created. Requires *Raise Material Request when
stock reaches re-order level* to be enabled in Stock Settings and at least one item whose projected
qty has fallen to its re-order level.

Run the app's own tests with:

```bash
bench --site your-site.local set-config allow_tests true
bench --site your-site.local run-tests --app draft_reorder_mr
```

### Uninstall

```bash
bench --site your-site.local uninstall-app draft_reorder_mr
```

The custom fields (and the column width change on *Check Availability in Warehouse*) are removed on
uninstall. Material Requests that were already created stay as they are.

#### License

MIT
