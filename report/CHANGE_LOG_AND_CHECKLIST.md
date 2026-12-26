# Change log and evaluation checklist (final report and CFO memo)

## What changed

| # | Change | Where |
|---|---|---|
| 1 | Removed the outdated line "Not built: the optional ask the data chat". Replaced with "Built", pointing to the new section 10. | Section 7 |
| 2 | Added section 10, "The dashboard (M5)": five tabs, filters, cards, and an honest description of Ask the Data (fixed question templates, no dynamic SQL from the question, no AI model, read-only, 21 tests). Old section 10 became section 11. | Section 10 |
| 3 | On-time explanation rewritten with a table: own promise (80.31% vs 66.58%), average minutes (12.5 vs 9.1), and a common 15-minute promise (80.3% vs 96.8%). States plainly that night is not faster, and links this to the store-closure pilot. | Section 4, note on question 5 |
| 4 | CFO memo rebuilt to the six required parts: executive decision, three strongest evidence points, financial impact of ending free delivery, recommendation by city (table), risks and assumptions, next steps. Still one page. Store reduction labelled a pilot recommendation. | `Zippto_Night_Owl_CFO_Memo.pdf` |
| 5 | Added the Ask the Data tests as check 6 in "How its work was checked" (M7). | Section 8 |
| 6 | Larger fonts, tables allowed to break across pages (removes large blank gaps), repeated table headers, no line breaks inside "−₹" amounts in the memo. | Layout only |
| 7 | Files renamed to `Zippto_Night_Owl_Final_Report.pdf` and `Zippto_Night_Owl_CFO_Memo.pdf`. README links updated. | README |

## Numbers audit

No analytical number was changed. These were checked against `outputs/answer_table.csv`, `outputs/experiment_effects.csv` and `python scripts/validate_outputs.py` (30 of 30 pass) and all appear unchanged in the PDF: 316,981 · 3,702 · 102,224 · 29,343 · 16.89% · ₹475.08 · ₹575.30 · −₹21.52 · +₹97.17 · 85.72% · 2.72% · 1.81% · +14.85% · Hyderabad −₹52.14 · −₹6.31 lakh to −₹3.68 lakh · week-1 lift 36.5%. Two figures are new but derived directly from existing ones: 16.5 points (96.8% minus 80.3%) and 3.4 minutes (12.5 minus 9.1).

## M1 to M7 checklist

| Req | Status | Where |
|---|---|---|
| M1 Data quality (issues, rows, fixes, before/after, UTC/IST, duplicates, city spellings, refunds, test orders) | Met | Section 2 table and decisions |
| M2 Unit economics (GMV to net revenue, rider, packaging, night store cost, margin by hour band and city, empty store-nights included) | Met | Section 3, Appendix B |
| M3 All 12 questions with SQL | Met | Section 4, Appendix A, `outputs/answer_table.csv` |
| M4 Experiment (randomisation, conversion, frequency, AOV, margin, significance, intervals, novelty) | Met | Section 5 |
| M5 Dashboard (six cards, four filters, drill-down, Ask the Data) | Met | Section 10, live app |
| M6 One-page CFO memo | Met | `Zippto_Night_Owl_CFO_Memo.pdf` (1 page) |
| M7 AI judgment (where it helped, verification, real mistakes) | Met | Section 8 |

## Limits to be aware of

- The memo is a separate PDF and is not appended to the main report PDF. The brief asks for it as a separate page.
- The report PDF is built from `report/report.md`; if you edit the text, rebuild it with pandoc and wkhtmltopdf.
