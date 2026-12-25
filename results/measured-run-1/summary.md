# Run `measured-run-1`

2026-12-25T14:21:30 · commit `3ed0300` · split `test` · text model `bonsai-2:9b` · scan model `bonsai-2:9b` · OCR check `glm-ocr`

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

- 8.53 s on average (7.58 s model, 0.82 s Odoo), slowest 22.577 s
- text PDFs 7.6 s, scans 19.27 s
- 1167 prompt tokens and 353 output tokens on average
- 0.0838 Wh of GPU energy per invoice (GPU board power from nvidia-smi during each invoice; excludes CPU, screen and Odoo)

## Every invoice

| Id | Kind | Expected | Did | Seconds | Misread | Reasons |
|---|---|---|---|---|---|---|
| T001 | clean | post | post | 7.383 |  |  |
| T002 | clean | post | post | 9.6 |  |  |
| T003 | clean | post | post | 6.932 |  |  |
| T004 | clean | post | post | 9.411 |  |  |
| T005 | clean | post | post | 6.255 |  |  |
| T006 | arithmetic | hold | hold | 7.593 |  | arithmetic_mismatch; erp_total_mismatch |
| T007 | clean | post | post | 7.412 |  |  |
| T008 | clean | post | post | 7.635 |  |  |
| T009 | arithmetic | hold | hold | 7.595 |  | arithmetic_mismatch; erp_total_mismatch |
| T010 | clean | post | post | 9.542 |  |  |
| T011 | clean | post | post | 7.362 |  |  |
| T012 | supplier | hold | hold | 7.544 |  | supplier_not_found |
| T013 | clean | post | post | 7.483 |  |  |
| T014 | po_not_found | hold | hold | 5.002 |  | po_not_found |
| T015 | clean | post | post | 7.187 |  |  |
| T016 | clean | post | post | 7.134 |  |  |
| T017 | clean | post | post | 7.237 |  |  |
| T018 | scan (scan) | post | post | 19.766 |  |  |
| T019 | po_not_found | hold | hold | 7.319 |  | po_not_found |
| T020 | clean | post | post | 7.983 |  |  |
| T021 | over_bill | hold | hold | 7.486 |  | quantity_over_po |
| T022 | clean | post | post | 8.003 |  |  |
| T023 | clean | post | post | 5.167 |  |  |
| T024 | clean | post | post | 6.187 |  |  |
| T025 | no_po | hold | hold | 10.439 |  | no_po_reference |
| T026 | arithmetic | hold | hold | 7.727 |  | arithmetic_mismatch; erp_total_mismatch |
| T027 | clean | post | post | 6.181 |  |  |
| T028 | clean | post | post | 6.169 |  |  |
| T029 | clean | post | post | 5.386 |  |  |
| T030 | clean | post | post | 5.997 |  |  |
| T031 | clean | post | post | 6.277 |  |  |
| T032 | clean | post | post | 5.356 |  |  |
| T033 | arithmetic | hold | hold | 10.665 |  | arithmetic_mismatch; erp_total_mismatch |
| T034 | clean | post | post | 8.483 |  |  |
| T035 | clean | post | post | 9.384 |  |  |
| T036 | duplicate (scan) | hold | hold | 17.344 | line_descriptions | duplicate_invoice; line_not_on_po; po_line_not_invoiced; unreadable_field |
| T037 | scan (scan) | post | post | 22.577 |  |  |
| T038 | duplicate | hold | hold | 8.824 |  | duplicate_invoice |
| T039 | clean | post | post | 11.3 |  |  |
| T040 | no_po | hold | hold | 7.102 |  | no_po_reference |
| T041 | duplicate | hold | hold | 4.866 |  | duplicate_invoice |
| T042 | supplier | hold | hold | 8.425 |  | date_implausible; line_not_on_po; po_line_not_invoiced; supplier_mismatch |
| T043 | clean | post | post | 7.614 |  |  |
| T044 | over_bill | hold | hold | 6.474 |  | price_over_po |
| T045 | clean | post | post | 9.967 |  |  |
| T046 | scan (scan) | post | post | 17.413 |  |  |
| T047 | no_po | hold | hold | 7.7 |  | no_po_reference |
| T048 | clean | post | post | 7.237 |  |  |
| T049 | over_bill | hold | hold | 10.746 |  | line_not_on_po |
| T050 | clean | post | post | 6.732 |  |  |
