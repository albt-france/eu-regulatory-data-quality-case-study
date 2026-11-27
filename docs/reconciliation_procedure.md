# Reconciliation procedure

Goal: every published country-year total of the Data Unit (fictional) either matches the Eurostat reference or carries
an explained, logged difference. Implementation: `sql/03_reconciliation.sql`.

## 1. Inputs

- Submissions: validated vehicle records (SIMULATED), x 4 (one simulated record = four registrations).
- Reference: Eurostat `road_eqr_carpda`, unit NR, EU27, 2023-2025, mapped to six energy groups
  (petrol and diesel use the "excluding hybrids" codes; OTHER = TOTAL minus the five groups, so the groups add up to TOTAL).
- Before anything else: the two Eurostat distributions (JSON API, bulk TSV) are compared cell by cell. Any mismatch
  stops the procedure.

## 2. Three layers

| Layer | What is loaded | Why it exists |
|---|---|---|
| naive | every on-time batch appended as received; unknown codes sent to OTHER | shows what a pipeline without controls would publish |
| validated | duplicates removed, corrections applied, codes resolved with the crosswalk; late batches not loaded | the figure the unit can stand behind today |
| revised | validated + late batches loaded in the revision cycle | the figure after the next revision |

Comparing layers traces each gap to one pipeline step (lineage), instead of a single unexplained number.

## 3. Tolerance and status

`within_tolerance` when |gap| <= 3 % of the Eurostat value **or** |gap| <= 200 registrations (absolute floor, so that
very small cells - e.g. LPG cars in a small Member State - are not escalated for rounding). Computed by country x year and
by country x year x energy group (a total can match while one energy group does not: code list changes).

## 4. Escalation

1. List every country-year outside tolerance in the validated layer (`recon_escalation`).
2. For each: look for a traced cause - late batch, rejected duplicate, code-list change, Eurostat flag on the reference.
3. Traced cause -> log it in `docs/data_issues_log.md`, publish the figure as provisional with the reason.
4. No traced cause -> query the Member State (submissions coordinator, fictional role) with the gap by energy group.
5. Close the item when the revised layer is within tolerance, or when the Member State confirms a definitional
   difference (documented in the catalogue under `known_quality`).

## 5. Result in this case study

Naive 78 / 81 country-years within tolerance, validated 79 / 81, revised 81 / 81. The two remaining gaps after
validation (AT 2024, SE 2025, about -8 %) are each explained by one late batch. Before deduplication PL 2024 was
+8.8 % above Eurostat.
