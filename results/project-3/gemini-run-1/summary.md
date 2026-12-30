# Run `gemini-run-1`

2026-12-31T04:34:40 · commit `b415177+uncommitted` · split `test` · text model `gemini-3.5-flash-lite` · scan model `gemini-3.5-flash-lite` · OCR check `none: scans read twice by the same model`

## Decisions

| | Count |
|---|---|
| Invoices | 50 |
| Clean and posted | 33 |
| Clean but held (a person has to look for nothing) | 0 |
| Broken and held | 17 |
| **Broken but posted** | **0** |
| Held for the expected reason | 17 of 17 |
| Posted with a misread field | 0 |
| Share sent to a human | 34% |

## Reading accuracy per field

| Field | Correct |
|---|---|
| supplier_name | 50 / 50 |
| invoice_number | 50 / 50 |
| invoice_date | 50 / 50 |
| po_number | 50 / 50 |
| currency | 50 / 50 |
| net_total | 50 / 50 |
| tax_rate | 50 / 50 |
| tax_amount | 50 / 50 |
| gross_total | 50 / 50 |
| line_count | 50 / 50 |
| line_descriptions | 50 / 50 |
| line_quantities | 50 / 50 |
| line_unit_prices | 50 / 50 |
| line_amounts | 50 / 50 |

Invoices with every field read correctly: 50 / 50

## Cost per invoice

- 4.85 s on average (4.85 s model, 0.0 s Odoo), slowest 36.292 s
- text PDFs 3.94 s, scans 15.29 s
- 934 prompt tokens and 354 output tokens on average
- $0.00117 per invoice at the provider's list price
- None Wh of GPU energy per invoice (not known: it runs on Google's machines)

## Every invoice

| Id | Kind | Expected | Did | Seconds | Misread | Reasons |
|---|---|---|---|---|---|---|
| T001 | clean | post | post | 6.864 |  |  |
| T002 | clean | post | post | 4.389 |  |  |
| T003 | clean | post | post | 5.21 |  |  |
| T004 | clean | post | post | 2.123 |  |  |
| T005 | clean | post | post | 2.932 |  |  |
| T006 | arithmetic | hold | hold | 2.261 |  | arithmetic_mismatch; erp_total_mismatch |
| T007 | clean | post | post | 5.316 |  |  |
| T008 | clean | post | post | 2.087 |  |  |
| T009 | arithmetic | hold | hold | 5.572 |  | arithmetic_mismatch; erp_total_mismatch |
| T010 | clean | post | post | 2.169 |  |  |
| T011 | clean | post | post | 2.6 |  |  |
| T012 | supplier | hold | hold | 9.879 |  | supplier_not_found |
| T013 | clean | post | post | 2.573 |  |  |
| T014 | po_not_found | hold | hold | 8.773 |  | po_not_found |
| T015 | clean | post | post | 7.584 |  |  |
| T016 | clean | post | post | 4.375 |  |  |
| T017 | clean | post | post | 3.543 |  |  |
| T018 | scan (scan) | post | post | 9.59 |  |  |
| T019 | po_not_found | hold | hold | 4.494 |  | po_not_found |
| T020 | clean | post | post | 2.241 |  |  |
| T021 | over_bill | hold | hold | 4.342 |  | quantity_over_po |
| T022 | clean | post | post | 6.035 |  |  |
| T023 | clean | post | post | 2.427 |  |  |
| T024 | clean | post | post | 2.126 |  |  |
| T025 | no_po | hold | hold | 5.21 |  | no_po_reference |
| T026 | arithmetic | hold | hold | 2.29 |  | arithmetic_mismatch; erp_total_mismatch |
| T027 | clean | post | post | 4.472 |  |  |
| T028 | clean | post | post | 2.91 |  |  |
| T029 | clean | post | post | 1.775 |  |  |
| T030 | clean | post | post | 5.359 |  |  |
| T031 | clean | post | post | 3.067 |  |  |
| T032 | clean | post | post | 1.862 |  |  |
| T033 | arithmetic | hold | hold | 3.441 |  | arithmetic_mismatch; erp_total_mismatch |
| T034 | clean | post | post | 3.33 |  |  |
| T035 | clean | post | post | 3.654 |  |  |
| T036 | duplicate (scan) | hold | hold | 7.429 |  | duplicate_invoice |
| T037 | scan (scan) | post | post | 7.853 |  |  |
| T038 | duplicate | hold | hold | 2.205 |  | duplicate_invoice |
| T039 | clean | post | post | 2.017 |  |  |
| T040 | no_po | hold | hold | 3.472 |  | no_po_reference |
| T041 | duplicate | hold | hold | 2.671 |  | duplicate_invoice |
| T042 | supplier | hold | hold | 5.413 |  | date_implausible; line_not_on_po; po_line_not_invoiced; supplier_mismatch |
| T043 | clean | post | post | 4.009 |  |  |
| T044 | over_bill | hold | hold | 5.925 |  | price_over_po |
| T045 | clean | post | post | 2.899 |  |  |
| T046 | scan (scan) | post | post | 36.292 |  |  |
| T047 | no_po | hold | hold | 2.883 |  | no_po_reference |
| T048 | clean | post | post | 4.472 |  |  |
| T049 | over_bill | hold | hold | 3.633 |  | line_not_on_po |
| T050 | clean | post | post | 4.213 |  |  |
