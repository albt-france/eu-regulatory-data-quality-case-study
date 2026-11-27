# Decision brief - new-car registration and CO2 submissions, 2023-2025

*For: the head of a fictional EU regulatory data unit. One page. Submissions are SIMULATED; reference figures are
PUBLIC DATA as published by Eurostat (road_eqr_carpda, CC BY 4.0). Scope: data quality and data use only, no opinion
on any EU policy.*

## Three findings

1. **One batch in six fails a blocking rule at first submission** (159 of 973, pass rate 83.7 %). Most failures repeat a
   few patterns - missing mass, power in W instead of kW, malformed identifiers, wrong row counts - and batches sent by
   CSV upload fail twice as often as those sent through the API (24 % vs 12 %).
2. **After validation, 79 of 81 country-years match Eurostat within 3 %; 81 of 81 after the revision cycle.** The two
   remaining gaps (about -8 %) are each explained by one batch filed after the deadline. A naive load would also have
   published a country-year 8.8 % too high because a corrected file was appended instead of replacing the original.
3. **Two apparent trends are artefacts.** A plug-in hybrid share that "falls to 0 %" is a retired code after a code
   list change; an average CO2 that "rises" in one Member State falls in every mass segment (the mix moved to heavier
   cars). The August dip seen in every country is seasonal and is not raised as a defect.

## Three recommendations (data quality and data use)

1. **Make resubmissions replace, not append.** Require a version number and the identifier of the batch being
   replaced; keep the uniqueness rule (R03) blocking at load.
2. **Version every code list and check codes against the version in force.** Publish the crosswalk with each new
   version and reject retired codes at intake (R10), so that a code change can never look like a market change.
3. **Publish each figure with its status.** Show "validated", "provisional - late batch" or "revised", load late batches
   in a fixed revision cycle, and show CO2 by mass segment next to the headline average.

## Confidence

| Figure | Confidence | Why |
|---|---|---|
| Registration counts by country and year | High | 81 / 81 within tolerance after revision; Eurostat JSON and bulk file identical |
| Shares by energy group | High after crosswalk | one code list change traced and corrected |
| Average CO2 | Medium | 0.3 % of values quarantined (CO2 = 0 on thermal cars); simulated attributes |
| Batch-risk model | Low | AUC 0.61 on 2025: use it to order the review queue only |

*Independent case study based on public data · fictional organisation · not affiliated with any EU institution,
employer or client.*
