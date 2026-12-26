# Run `project-2/practice-in-cluster`

2026-12-27T01:41:22 · commit `262738c+uncommitted` · split `practice` · text model `see service config` · scan model `see service config` · OCR check `see service config`

## Decisions

| | Count |
|---|---|
| Invoices | 10 |
| Clean and posted | 6 |
| Clean but held (a person has to look for nothing) | 0 |
| Broken and held | 4 |
| **Broken but posted** | **0** |
| Held for the expected reason | 4 of 4 |
| Posted with a misread field | 0 |
| Share sent to a human | 40% |

## Reading accuracy per field

| Field | Correct |
|---|---|
| supplier_name | 10 / 10 |
| invoice_number | 10 / 10 |
| invoice_date | 10 / 10 |
| po_number | 10 / 10 |
| currency | 10 / 10 |
| net_total | 10 / 10 |
| tax_rate | 10 / 10 |
| tax_amount | 10 / 10 |
| gross_total | 10 / 10 |
| line_count | 10 / 10 |
| line_descriptions | 10 / 10 |
| line_quantities | 10 / 10 |
| line_unit_prices | 10 / 10 |
| line_amounts | 10 / 10 |

Invoices with every field read correctly: 10 / 10

## Cost per invoice

- 7.82 s on average (7.21 s model, 0.53 s Odoo), slowest 25.327 s
- text PDFs 5.88 s, scans 25.33 s
- 1264 prompt tokens and 353 output tokens on average
- 0.086 Wh of GPU energy per invoice (GPU board power from nvidia-smi during each invoice; excludes CPU, screen and Odoo)

## Every invoice

| Id | Kind | Expected | Did | Seconds | Misread | Reasons |
|---|---|---|---|---|---|---|
| P01 | scan (scan) | post | post | 25.327 |  |  |
| P02 | clean | post | post | 5.478 |  |  |
| P03 | over_bill | hold | hold | 6.306 |  | quantity_over_po |
| P04 | clean | post | post | 7.445 |  |  |
| P05 | arithmetic | hold | hold | 5.009 |  | arithmetic_mismatch; erp_total_mismatch |
| P06 | clean | post | post | 6.17 |  |  |
| P07 | clean | post | post | 6.328 |  |  |
| P08 | no_po | hold | hold | 5.856 |  | no_po_reference |
| P09 | duplicate | hold | hold | 6.228 |  | duplicate_invoice |
| P10 | clean | post | post | 4.078 |  |  |
