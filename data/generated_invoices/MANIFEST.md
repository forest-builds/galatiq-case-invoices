# Generated invoice edge cases

Manual-upload PDFs produced by `python data/generate_pdfs.py`.

| File | Expected | Signal |
|------|----------|--------|
| `invoice_edge_2001_clean_approval.pdf` | approve | Clean known items, in stock, matching math. |
| `invoice_edge_2002_duplicate_a.pdf` | approve first, then duplicate trigger when paired with 2003 | First copy of a duplicated invoice number. |
| `invoice_edge_2003_duplicate_b.pdf` | escalate_to_human if run after 2002 on the same ledger | Same invoice number as 2002, different source file. |
| `invoice_edge_2004_stock_exceeded.pdf` | reject | Requests more WidgetA than seeded inventory. |
| `invoice_edge_2005_unknown_item.pdf` | reject | Unknown catalog item should fail closed. |
| `invoice_edge_2006_math_warning_small.pdf` | approve with MATH_MISMATCH warning | Line math and total math mismatch below the large-invoice threshold. |
| `invoice_edge_2007_large_price_warning.pdf` | escalate_to_human | Large invoice over $10,000 with warning-level price deviation. |
| `invoice_edge_2008_fraud_language.pdf` | escalate_to_human | Urgency, wire-transfer language, and non-absolute due date. |
| `invoice_edge_2009_zero_total.pdf` | reject | Zero total must not reach payment. |
| `invoice_edge_2010_malformed_due_date.pdf` | reject | Digit-bearing but impossible date should remain unresolved after repair. |
| `invoice_edge_2011_missing_vendor.pdf` | reject | Missing vendor line should be DATA_INTEGRITY. |
| `invoice_edge_2012_ocr_artifacts.pdf` | approve | OCR-like zeros and spaced item names should normalize cleanly. |
| `invoice_edge_2013_image_only_scan.pdf` | approve if OCR is available and accurate; reject/fail closed if OCR is unavailable | Image-only scanned PDF with no native text layer. |

Notes:
- Run duplicate files 2002 then 2003 on the same ledger to trigger `DUPLICATE_INVOICE`.
- The image-only scan depends on local OCR support; fail-closed rejection is acceptable when OCR is unavailable.
