# Run `project-2/cluster-run-1`

2026-12-27T01:47:47 · commit `af5c57e+uncommitted` · split `test` · text model `see service config` · scan model `see service config` · OCR check `see service config`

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
| line_descriptions | 49 / 50 |
| line_quantities | 50 / 50 |
| line_unit_prices | 50 / 50 |
| line_amounts | 50 / 50 |

Invoices with every field read correctly: 49 / 50

## Cost per invoice

- 6.73 s on average (6.23 s model, 0.43 s Odoo), slowest 16.425 s
- text PDFs 6.02 s, scans 14.86 s
- 1167 prompt tokens and 353 output tokens on average
- 0.0765 Wh of GPU energy per invoice (GPU board power from nvidia-smi during each invoice; excludes CPU, screen and Odoo)

## Every invoice

| Id | Kind | Expected | Did | Seconds | Misread | Reasons |
|---|---|---|---|---|---|---|
| T001 | clean | post | post | 6.326 |  |  |
| T002 | clean | post | post | 7.919 |  |  |
| T003 | clean | post | post | 5.441 |  |  |
| T004 | clean | post | post | 7.951 |  |  |
| T005 | clean | post | post | 5.291 |  |  |
| T006 | arithmetic | hold | hold | 6.58 |  | arithmetic_mismatch; erp_total_mismatch |
| T007 | clean | post | post | 6.436 |  |  |
| T008 | clean | post | post | 6.469 |  |  |
| T009 | arithmetic | hold | hold | 6.886 |  | arithmetic_mismatch; erp_total_mismatch |
| T010 | clean | post | post | 8.354 |  |  |
| T011 | clean | post | post | 6.481 |  |  |
| T012 | supplier | hold | hold | 6.661 |  | supplier_not_found |
| T013 | clean | post | post | 6.379 |  |  |
| T014 | po_not_found | hold | hold | 4.223 |  | po_not_found |
| T015 | clean | post | post | 6.094 |  |  |
| T016 | clean | post | post | 5.927 |  |  |
| T017 | clean | post | post | 5.913 |  |  |
| T018 | scan (scan) | post | post | 16.425 |  |  |
| T019 | po_not_found | hold | hold | 5.905 |  | po_not_found |
| T020 | clean | post | post | 6.675 |  |  |
| T021 | over_bill | hold | hold | 6.181 |  | quantity_over_po |
| T022 | clean | post | post | 6.552 |  |  |
| T023 | clean | post | post | 4.001 |  |  |
| T024 | clean | post | post | 4.921 |  |  |
| T025 | no_po | hold | hold | 8.46 |  | no_po_reference |
| T026 | arithmetic | hold | hold | 6.01 |  | arithmetic_mismatch; erp_total_mismatch |
| T027 | clean | post | post | 5.007 |  |  |
| T028 | clean | post | post | 4.963 |  |  |
| T029 | clean | post | post | 4.283 |  |  |
| T030 | clean | post | post | 5.082 |  |  |
| T031 | clean | post | post | 5.104 |  |  |
| T032 | clean | post | post | 4.132 |  |  |
| T033 | arithmetic | hold | hold | 8.208 |  | arithmetic_mismatch; erp_total_mismatch |
| T034 | clean | post | post | 6.77 |  |  |
| T035 | clean | post | post | 7.711 |  |  |
| T036 | duplicate (scan) | hold | hold | 13.217 | line_descriptions | duplicate_invoice; line_not_on_po; po_line_not_invoiced; unreadable_field |
| T037 | scan (scan) | post | post | 16.086 |  |  |
| T038 | duplicate | hold | hold | 6.657 |  | duplicate_invoice |
| T039 | clean | post | post | 8.187 |  |  |
| T040 | no_po | hold | hold | 4.194 |  | no_po_reference |
| T041 | duplicate | hold | hold | 3.769 |  | duplicate_invoice |
| T042 | supplier | hold | hold | 4.93 |  | date_implausible; line_not_on_po; po_line_not_invoiced; supplier_mismatch |
| T043 | clean | post | post | 6.039 |  |  |
| T044 | over_bill | hold | hold | 4.991 |  | price_over_po |
| T045 | clean | post | post | 7.562 |  |  |
| T046 | scan (scan) | post | post | 13.711 |  |  |
| T047 | no_po | hold | hold | 4.765 |  | no_po_reference |
| T048 | clean | post | post | 4.298 |  |  |
| T049 | over_bill | hold | hold | 7.212 |  | line_not_on_po |
| T050 | clean | post | post | 5.131 |  |  |
