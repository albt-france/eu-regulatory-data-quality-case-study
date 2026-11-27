# Assumptions behind the simulated data (SIMULATED - not official data)

These are modelling choices, not facts about the EU car market. Code: `src/simulate_submissions.py`, seed 42.

## Volumes
- 27 Member States (real ISO codes), registration years 2023-2025.
- Records per country x year x energy group = Eurostat value (`road_eqr_carpda`, unit NR) / 4, times (1 + noise,
  sd 0.4 %). **Scale: one simulated record = four registrations** (about 8.1 million records for 32.4 million
  registrations).
- Energy groups: PETROL (`PET_X_HYB`), DIESEL (`DIE_X_HYB`), HEV (`ELC_PET_HYB` + `ELC_DIE_HYB`),
  PHEV (`ELC_PET_PI` + `ELC_DIE_PI`), BEV (`ELC`), OTHER (TOTAL minus the five).
- Months: one seasonal profile for all countries (August about 35 % below July), with small country noise.

## Vehicle attributes
| Energy | Mass mean / sd (kg) | Power (kW) | WLTP CO2 (g/km) |
|---|---|---|---|
| Petrol | 1,300 / 180 | 0.070 x mass | 35 + 0.065 x mass + 0.25 x power |
| Diesel | 1,600 / 220 | 0.068 x mass | 25 + 0.060 x mass + 0.20 x power |
| HEV | 1,500 / 180 | 0.070 x mass | 15 + 0.052 x mass + 0.15 x power |
| PHEV | 1,950 / 220 | 0.090 x mass | 5 + 0.012 x mass + 0.03 x power |
| BEV | 1,900 / 260 | 0.085 x mass | 0 |
| Other (LPG, gas...) | 1,350 / 180 | 0.060 x mass | 30 + 0.058 x mass + 0.22 x power |

Plus a fixed offset per fictional manufacturer (sd 80 kg), noise on power (sd 15 kW) and CO2 (sd 4-8 g/km),
and a 2 % yearly decrease of CO2 at equal mass and power. Electric range: BEV 420 km (sd 80), PHEV 70 km (sd 15).

## Entities
- Manufacturers `MFR01`-`MFR40` (Zipf-like shares, five of them BEV-focused) in eight fictional groups `GRP01`-`GRP08`.
  No real brand anywhere in the simulated data.
- Vehicles `V00000001`...: identifiers only, never VIN-like numbers.
- One batch per country x month (`SUB-CC-YYYY-MM`), filed 5-45 days after month end; deadline 28 February of the
  following year. Channel per country: portal XML, CSV upload or API.

## Batch risk (for the classifier)
A batch has random quality problems with probability `logistic(-3.4 + 2.2 CSV + 0.9 XML + 0.06 (lag - 25)
+ 1.0 small batch + country effect)`; problems: missing mass, power in W, malformed identifiers, CO2 typing errors,
wrong declared row count (2-6 % of the batch rows).

## Planted events
Eight events (duplicate resubmission, unit error, code list change, late batches, Simpson's paradox, leakage column,
CO2 = 0 default values, August seasonality) are planted to test the controls. They are listed in the simulator code;
the issues they cause are logged in `docs/data_issues_log.md`.
