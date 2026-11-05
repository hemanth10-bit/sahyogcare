# Data inventory (public sources; ADR-04)

Each public source: where it came from, when, its licence, what we derived. Raw downloads live under `data/raw/` (git-ignored); only derived files are committed.

## NLEM 2022 (India's National List of Essential Medicines)
- **What:** Schedule-I of the Drugs (Prices Control) Order, 2013 as substituted by Gazette of India S.O. 5249(E), Ministry of Chemicals and Fertilizers (Department of Pharmaceuticals), 11 Nov 2022. The list was launched 13 Sep 2022 with 384 medicines ([PIB](https://pib.gov.in/PressReleasePage.aspx?PRID=1858931)).
- **Downloaded:** 2026-11-05, 51-page PDF, from a third-party copy ([thehealthmaster.com](https://thehealthmaster.com/wp-content/uploads/2022/11/S.O.-5249E-dt-11-11-2022-National-List-of-Essential-Medicines-2022-EC-Act-1955.pdf)). I could not reach an official MoHFW, NPPA or CDSCO file. **Verify it against the Gazette copy on egazette.gov.in before relying on it.** SHA-256 of the file we hold: `fb9008ededaa752a2fbf485e26030f6dc6caf5809c74255dfd9da641eb2f49fb`.
- **Licence:** a Government of India statutory notification. Reuse terms are **not confirmed**; the owner should confirm before this leaves a demo.
- **Derived:** `data/reference/nlem_2022_medicines.csv` (456 rows, 383 distinct medicine names) by `data/transforms/nlem.py`: `nlem_no`, `section`, `medicine`, `levels` (P primary, S secondary, T tertiary care), `forms_and_strengths`. Tests: `data/transforms/tests/test_nlem.py`.
- **Known limits:** text extracted from a PDF table, so a few rows may be merged or missing (6.2.1.13 is known to be lost) and `section` is blank when a heading was not recognised. Combination medicines appear as written, with (A)/(B) markers. It lists generic names, dose forms and strengths, **not** brands, prices or stock.
- **Use:** a candidate formulary for the scribe's grounding and stock checks (ADR-20). **Not clinically validated.**

## Looked for and not obtained
- **ICD-10 / diseases:** the ABDM FHIR value set at nrces.in holds only 7 sample codes, not the full list. The full ICD-10 is published by WHO under its own terms; I did not download it.
- **SNOMED CT (India edition):** needs a licence through NRCeS / the licensing service; not downloaded.
- **Jan Aushadhi (PMBJP) product list:** the official site is a script-driven app and the list page I tried returned 404; no downloadable file found.
- **Indian Pharmacopoeia:** sold by the Indian Pharmacopoeia Commission; not downloaded.
