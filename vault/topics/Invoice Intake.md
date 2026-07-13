---
tags: [topic, engineering]
---

# Invoice Intake

## Formats

txt · csv · json · xml · **pdf** · **xlsx**  

Detection: **content sniff first**, extension second. Unknown → `quarantine` + CRITICAL (fail closed).

## PDF path

1. Native `extract_text`  
2. If thin/empty → **OCR** (pypdfium2 render + Tesseract)  
3. Else `SOURCE_UNREADABLE`  

OCR is the real production win for scans; fixtures are mostly born-digital text PDFs.

## Links

- [[Galatiq Case]]  
- [[Deterministic vs Agentic]]  
- [[Segregation of Duties]]  
- [[Home]]  
- Code: `adapters/parsers/` (`_detect.py`, `pdf.py`, `xlsx_.py`)  
- Tests: `tests/test_parser_robustness.py`
