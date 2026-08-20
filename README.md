## Draft Reorder MR

Custom app for **ERPNext v15**: the Material Requests that ERPNext raises automatically from
re-order levels are left in **draft** instead of being submitted, so a buyer or stock manager
reviews them first.

### Install

```bash
cd ~/frappe-bench
bench get-app draft_reorder_mr https://github.com/ahmed-alani-hb/draft_reorder_MR
bench --site your-site.local install-app draft_reorder_mr
bench restart
```

Upgrade with `bench update --apps draft_reorder_mr` (or `git pull` + `bench --site your-site.local migrate`).

### Settings

Two checkboxes are added to **Stock Settings**, next to *Raise Material Request when stock reaches
re-order level*, both on by default:

| Setting | Effect |
| --- | --- |
| Create Re-order Material Requests as Draft | Auto re-order Material Requests stay at docstatus 0. Untick to get stock ERPNext behaviour back. |
| Skip Items With a Pending Draft Re-order Material Request | Item / warehouse combinations that already have an unsubmitted re-order Material Request are skipped on the next run. |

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

The three custom fields are removed on uninstall. Material Requests that were already created stay
as they are.

#### License

MIT
