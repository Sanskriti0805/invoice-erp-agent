# Run `measured-run-2`

2026-12-25T14:29:49 · commit `a759c6c` · split `test` · text model `bonsai-2:9b` · scan model `bonsai-2:9b` · OCR check `glm-ocr`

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

- 8.79 s on average (7.68 s model, 0.98 s Odoo), slowest 18.414 s
- text PDFs 8.18 s, scans 15.82 s
- 1167 prompt tokens and 353 output tokens on average
- 0.0842 Wh of GPU energy per invoice (GPU board power from nvidia-smi during each invoice; excludes CPU, screen and Odoo)

## Every invoice

| Id | Kind | Expected | Did | Seconds | Misread | Reasons |
|---|---|---|---|---|---|---|
| T001 | clean | post | post | 8.181 |  |  |
| T002 | clean | post | post | 9.954 |  |  |
| T003 | clean | post | post | 7.144 |  |  |
| T004 | clean | post | post | 9.822 |  |  |
| T005 | clean | post | post | 6.497 |  |  |
| T006 | arithmetic | hold | hold | 7.927 |  | arithmetic_mismatch; erp_total_mismatch |
| T007 | clean | post | post | 7.398 |  |  |
| T008 | clean | post | post | 7.18 |  |  |
| T009 | arithmetic | hold | hold | 7.579 |  | arithmetic_mismatch; erp_total_mismatch |
| T010 | clean | post | post | 9.023 |  |  |
| T011 | clean | post | post | 7.675 |  |  |
| T012 | supplier | hold | hold | 8.222 |  | supplier_not_found |
| T013 | clean | post | post | 7.882 |  |  |
| T014 | po_not_found | hold | hold | 6.813 |  | po_not_found |
| T015 | clean | post | post | 7.694 |  |  |
| T016 | clean | post | post | 7.487 |  |  |
| T017 | clean | post | post | 7.493 |  |  |
| T018 | scan (scan) | post | post | 18.414 |  |  |
| T019 | po_not_found | hold | hold | 7.489 |  | po_not_found |
| T020 | clean | post | post | 10.625 |  |  |
| T021 | over_bill | hold | hold | 7.824 |  | quantity_over_po |
| T022 | clean | post | post | 8.2 |  |  |
| T023 | clean | post | post | 5.739 |  |  |
| T024 | clean | post | post | 9.467 |  |  |
| T025 | no_po | hold | hold | 16.785 |  | no_po_reference |
| T026 | arithmetic | hold | hold | 12.918 |  | arithmetic_mismatch; erp_total_mismatch |
| T027 | clean | post | post | 9.059 |  |  |
| T028 | clean | post | post | 6.294 |  |  |
| T029 | clean | post | post | 5.471 |  |  |
| T030 | clean | post | post | 6.092 |  |  |
| T031 | clean | post | post | 9.803 |  |  |
| T032 | clean | post | post | 5.436 |  |  |
| T033 | arithmetic | hold | hold | 9.97 |  | arithmetic_mismatch; erp_total_mismatch |
| T034 | clean | post | post | 9.657 |  |  |
| T035 | clean | post | post | 9.186 |  |  |
| T036 | duplicate (scan) | hold | hold | 13.382 | line_descriptions | duplicate_invoice; line_not_on_po; po_line_not_invoiced; unreadable_field |
| T037 | scan (scan) | post | post | 16.511 |  |  |
| T038 | duplicate | hold | hold | 7.728 |  | duplicate_invoice |
| T039 | clean | post | post | 10.261 |  |  |
| T040 | no_po | hold | hold | 4.945 |  | no_po_reference |
| T041 | duplicate | hold | hold | 5.229 |  | duplicate_invoice |
| T042 | supplier | hold | hold | 5.878 |  | date_implausible; line_not_on_po; po_line_not_invoiced; supplier_mismatch |
| T043 | clean | post | post | 7.148 |  |  |
| T044 | over_bill | hold | hold | 10.682 |  | price_over_po |
| T045 | clean | post | post | 9.941 |  |  |
| T046 | scan (scan) | post | post | 14.984 |  |  |
| T047 | no_po | hold | hold | 6.312 |  | no_po_reference |
| T048 | clean | post | post | 5.465 |  |  |
| T049 | over_bill | hold | hold | 8.821 |  | line_not_on_po |
| T050 | clean | post | post | 9.68 |  |  |
