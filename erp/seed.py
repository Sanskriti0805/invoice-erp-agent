# Runs INSIDE the Odoo container, through `odoo shell` (see erp/reset.py). `env` is provided.
#
# Loads data/master.json into a fresh database:
#   - the buyer company, Swiss chart of accounts, CHF
#   - six suppliers, their products, and the purchase orders (confirmed)
#   - a restricted "AP agent" user with an API key, which the agent uses
#
# The last line printed is APIKEY=<key>; reset.py writes it to .env.
import json
import os
from datetime import datetime, timedelta

m = json.load(open(os.environ.get("MASTER_JSON", "/mnt/data/master.json"), encoding="utf-8"))

# --- company -----------------------------------------------------------------------------
company = env.company
chf = env.ref("base.CHF")
chf.active = True
zip_code, _, city = m["buyer"]["city"].partition(" ")
company.partner_id.write({"name": m["buyer"]["name"], "street": m["buyer"]["street"],
                          "zip": zip_code, "city": city, "country_id": env.ref("base.ch").id})
company.write({"name": m["buyer"]["name"], "country_id": env.ref("base.ch").id})
print("chart before:", company.chart_template, company.currency_id.name)
if company.chart_template != "ch":
    env["account.chart.template"].try_loading("ch", company=company, install_demo=False)
assert company.currency_id == chf, company.currency_id.name
# The invoices in the test set compute VAT on the document total, so Odoo must too.
company.tax_calculation_rounding_method = "round_globally"

rate = float(m["tax_rate"])
tax = company.account_purchase_tax_id
if not tax or abs(tax.amount - rate) > 1e-6:
    tax = env["account.tax"].search([("company_id", "=", company.id), ("type_tax_use", "=", "purchase"),
                                     ("amount", "=", rate), ("amount_type", "=", "percent"),
                                     ("price_include_override", "!=", "tax_included")], limit=1)
assert tax, f"no {rate}% purchase tax in the chart of accounts"
print("purchase tax:", tax.name, tax.amount)

# --- suppliers and products --------------------------------------------------------------
partners = {}
for s in m["suppliers"]:
    zip_code, _, city = s["city"].partition(" ")
    partners[s["key"]] = env["res.partner"].create({
        "name": s["name"], "is_company": True, "supplier_rank": 1, "street": s["street"],
        "zip": zip_code, "city": city, "country_id": env.ref("base.ch").id})

products = {}
for p in m["products"]:
    products[p["sku"]] = env["product.product"].create({
        "name": p["name"], "default_code": p["sku"], "type": "consu",
        "standard_price": float(p["price"]), "purchase_method": "purchase",   # bill on ordered quantities
        "supplier_taxes_id": [(6, 0, tax.ids)], "purchase_ok": True, "sale_ok": False})

# --- purchase orders ---------------------------------------------------------------------
for po in m["purchase_orders"]:
    when = datetime.fromisoformat(po["date"]) + timedelta(hours=9)
    order = env["purchase.order"].create({
        "name": po["number"], "partner_id": partners[po["supplier"]].id, "date_order": when,
        "order_line": [(0, 0, {"product_id": products[ln["sku"]].id, "product_qty": ln["quantity"],
                               "price_unit": float(ln["unit_price"]), "tax_ids": [(6, 0, tax.ids)],
                               "date_planned": when}) for ln in po["lines"]]})
    order.button_confirm()
    order.date_approve = when
    assert order.state == "purchase" and order.name == po["number"], (order.name, order.state)
print("purchase orders:", env["purchase.order"].search_count([]))

# --- the agent's own user ----------------------------------------------------------------
# Purchase user (read orders) + accounting bookkeeper rights (create and post vendor bills).
# No settings access, no password: it can only be used through its API key.
groups = env.ref("purchase.group_purchase_user") | env.ref("account.group_account_invoice")
agent = env["res.users"].create({"name": "AP agent (bot)", "login": "ap-agent",
                                 "group_ids": [(6, 0, (groups | env.ref("base.group_user")).ids)]})
key = env["res.users.apikeys"].with_user(agent).sudo()._generate(
    "rpc", "invoice-erp-agent", datetime.now() + timedelta(days=90))
# Two more users for the assistant desk (service/desk.py), each with less power than the agent:
#   ap-reader  can read bills and orders; Odoo refuses any write
#   ap-clerk   can also create draft bills; Odoo refuses to let it post one
for login, name, group, tag in [("ap-reader", "AP desk reader (bot)", "account.group_account_readonly", "READERKEY"),
                                ("ap-clerk", "AP desk clerk (bot)", "purchase.group_purchase_user", "CLERKKEY")]:
    user = env["res.users"].create({"name": name, "login": login,
                                    "group_ids": [(6, 0, (env.ref(group) | env.ref("base.group_user")).ids)]})
    print(tag + "=" + env["res.users.apikeys"].with_user(user).sudo()._generate(
        "rpc", f"invoice-erp-agent {login}", datetime.now() + timedelta(days=90)))
# A fresh Odoo database has the administrator password "admin". Replace it when one is supplied.
if os.environ.get("ODOO_ADMIN_PASSWORD"):
    env.ref("base.user_admin").password = os.environ["ODOO_ADMIN_PASSWORD"]
    print("administrator password set from the environment")
env.cr.commit()
print("APIKEY=" + key)
