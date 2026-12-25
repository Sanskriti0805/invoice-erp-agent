# Run `practice-1`

2026-12-25T14:17:51 · commit `e6afbd4+uncommitted` · split `practice` · text model `bonsai-2:9b` · scan model `bonsai-2:9b` · OCR check `glm-ocr`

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

- 8.78 s on average (7.75 s model, 0.79 s Odoo), slowest 25.386 s
- text PDFs 6.94 s, scans 25.39 s
- 1264 prompt tokens and 353 output tokens on average
- 0.0891 Wh of GPU energy per invoice (GPU board power from nvidia-smi during each invoice; excludes CPU, screen and Odoo)

## Every invoice

| Id | Kind | Expected | Did | Seconds | Misread | Reasons |
|---|---|---|---|---|---|---|
| P01 | scan (scan) | post | post | 25.386 |  |  |
| P02 | clean | post | post | 6.8 |  |  |
| P03 | over_bill | hold | hold | 7.294 |  | quantity_over_po |
| P04 | clean | post | post | 8.685 |  |  |
| P05 | arithmetic | hold | hold | 5.983 |  | arithmetic_mismatch; erp_total_mismatch |
| P06 | clean | post | post | 7.169 |  |  |
| P07 | clean | post | post | 7.511 |  |  |
| P08 | no_po | hold | hold | 6.98 |  | no_po_reference |
| P09 | duplicate | hold | hold | 6.63 |  | duplicate_invoice |
| P10 | clean | post | post | 5.372 |  |  |
