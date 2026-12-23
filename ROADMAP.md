# Growatt Guard Roadmap

Last reviewed: 2026-12-23

This is the working backlog for Growatt Guard. Priorities favor inverter safety,
low Growatt API pressure, trustworthy decisions, and clear operations before
convenience or larger product ideas.

## Next Up

This is the handoff queue: concrete tasks any agent can pick up without the
conversation that produced them. `AGENTS.md` explains how to use it. Each task
carries its evidence, the steps, and what "done" means. Remove a task when it
is finished and record anything it uncovered as a new task, an entry under
Settled Decisions (answered questions) or one under Standing Watches (shipped
acceptance conditions). Keep entries public-safe: no IDs, serials, domains, or
credentials.

*(Empty — no open tasks.)*

## Settled Decisions

Answered questions, with the measurements that answered them. Nothing here is
queue work: read one only if its stated reopen condition fires, or if a new
observation contradicts it. Closed items keep their N-numbers so older notes
still resolve.

### N35. Watch the hourly-profile night estimate for a step up in overnight load

- Status: **closed 2026-12-20, verdict "leave the 14-day hourly-profile median as-is"**.
  Reopen only if a scheduled or unscheduled cut lands on a short morning and the
  battery reaches the `25%` SBU guard.
- Why / Evidence: `morning-watch` fired on 2026-12-13 (`estate-24h` profile,
  sunny forecast): the night arrived at sunrise at `26%` at `06:36` against a
  `30%` sunrise target. The 18:00 plan (`hourly profile median (weekend,
  12.78h)`, `1596 W`) ended `topup-target-reached` at `79%` at `22:05`, which
  was not clamped, but the house then ran `2.7-3.2 kW` until `01:20` and the
  plan needed a second window. That `01:20` window (`1623 W` planned, same
  source) completed `topup-target-reached` at `56%` at `02:29`, then the mean
  discharge to `06:36` was about `2240 W` (`+38%` on plan), draining `30`
  points in `4.1 h`. The `04:20`-`05:40` checks all ended `topup-skipped-short`
  (`5.8`-`15.2 min` < the `20 min` minimum), as designed. The inverter took
  grid at `06:51` at `26%`; the SBU guard (`25%`) was never reached, and the
  grid was on all night, so no harm was done.
- Weekly read, 2026-12-20 (done condition `(b)` fired, then load reverted): all
  seven nights from `2026-12-14` through `2026-12-20` ran on `estate-24h` with
  `hourly profile median` and a `30%` sunrise target, and `morning-watch` was
  clean across all seven mornings. Mean `00:00-06:00` load and sunrise SOC
  (around `06:48`):
  - `12-07`..`12-11` baseline: `1140`, `1099`, `1197`, `1119`, `1135 W` → arrived
    `48-54%` (`+18` to `+24`).
  - `12-12`: `1801 W` → needed `04:00` `late-safety` second window.
  - `12-13`: `2232 W` → needed `01:20` second window, sunrise `26%` (`-4`).
  - `12-14`: `2175 W` → `18:00` window (`1778 W`) reached `86%` at `21:48`,
    needed `03:00` `late-safety` (`47% -> 50%`, `topup-expired`), sunrise `28%`
    (`-2`).
  - `12-15`: `2350 W` → `18:00` window (`1718 W`) reached `82%` at `22:22`,
    needed `03:00` `late-safety` (`43% -> 48%`, AC-charge stayed closed, see
    N36), sunrise `45%`.
  - `12-16`: `2009 W` → `00:00` reserve window (`1602 W`, `60% -> 64%`), sunrise
    `27%` (`-3`).
  - `12-17`: `1662 W` → `18:00` window expired short (`61% -> 67%`,
    `implied_rate_w=462`) during an unscheduled `18:52-20:07` grid outage,
    `22:00` window reached `74%` at `23:12`, sunrise `29%` (`-1`).
  - `12-18`: `1662 W` → `18:00` window expired short (`50% -> 67%` vs `77.4%`
    target, `implied_rate_w=994`), no late-safety per N36, sunrise `30%` (`0`).
  - `12-19`: `1519 W` → `18:00` window (`1783 W`) reached `88%` early (`167/219
    min`, `implied_rate_w=2050`), sunrise `33%` (`+3`).
  - `12-20`: `1273 W` → `18:00` window (`1802 W`) reached `80%` early (`247/303
    min`, `implied_rate_w=1896`), `05:00`/`05:20`/`05:40` skipped cleanly under
    N36 (`topup-skipped-profile`), sunrise `40%` (`+10`). Post-window
    (`22:07-06:52`, `8.75 h`) measured mean load `1353 W` and mean `discharge_w`
    `1437 W` (`~40` points drained); counterfactual at `1437 W` needed `~72%`
    at `22:07` (`~8` points / `~2.4 kWh` overshoot from the 14-day median still
    carrying the `12-12`..`12-16` heavy-load nights).
- Verdict: five consecutive nights (`12-12`..`12-16`) ran `>= 1.8 kW` and met
  done condition `(b)`, then overnight load stepped back down (`1662` → `1519`
  → `1273 W`) and arrivals returned to `30%` → `33%` → `40%`. Throughout the
  five-night episode the `25%` SBU guard was never reached (lowest sunrise
  `26%`), and the 14-day median over-estimated before `12-12`, under-estimated
  during `12-12`..`12-16`, and over-estimated again on `12-20` — two-sided
  variance, not a directional bias. Per the owner's 2026-12-13 decision, no
  estimate change that buys sunrise margin with extra grid is made.
- Owner decision, 2026-12-13: no estimate change that buys sunrise margin with
  extra grid. The candidate weighed was same-night scaling, which multiplies
  the remaining hours' median by tonight's observed/profile ratio (upward only,
  capped at about `x1.3`, after about 2 h of the night). On 2026-12-13 it would
  have planned `~1980 W` against `1623 W` and arrived at `~31%` instead of
  `26%`, for about `1.5 kWh` of extra grid on heavy nights, which the owner
  declined. A shorter or recency-weighted window was also ruled out: it breaks
  weekend coverage (N32), and on 2026-12-13 it would have planned lower than
  `1623 W`, because the step up began only the night before. On the
  `estate-24h` profile, a few points short of the `30%` sunrise target is
  accepted; the `25%` SBU guard remains the floor. Reopen only if a scheduled
  or unscheduled cut lands on a short morning and the battery reaches the
  guard.

### N36. No late-safety top-up on the 24h profile

- Status: **decided 2026-12-15**. Evening reserve top-up stays. Reopen only if a
  24h-profile night reaches the 20% cutoff before sunrise after the evening
  window has completed.
- Why / Evidence: `estate-24h` has no morning cut. On 2026-12-15 the evening
  reserve ran `18:00`–`22:22` (`54%` to `82%`, hourly profile). The house then
  drew about `2.5 kW`, and the `03:00` late-safety window started at `43%` for
  a `48%` target, finishing on target at `03:54`. The return to SBU was
  accepted and the inverter stayed in AC charge anyway. That second window is
  what closed the grid relay. Without the evening charge, `54%` at `18:00` at
  that load reaches the `20%` cutoff around `22:00`, so the evening window
  stays.
- Change: `estate-24h` sets `late_safety` false. Checks inside
  `AUTO_TOPUP_MIN_HOURS_TO_SUNRISE` skip without a mode write. Cut profiles
  are unchanged.

### N33. Prevent a `06:00` under-threshold hold from finishing just before `07:00` and re-triggering

- Status: **closed 2026-11-30, verdict "leave N29 as shipped"**. Reopen only if
  a second `06:00` under-threshold double-hold occurs (if reopened, scope the
  headroom increase narrowly to holds that would finish before `07:00`, so
  `06:30`/`06:40` starts keep `+3%`).
- Why / Evidence: N29's first live exercise on 2026-11-30 (`rainy/cloudy`, `45%`
  threshold) entered `06:00` at `42%` (`< 45%`), took N29 Option 2's `+3%`
  headroom (`48%` target), completed `topup-target-reached` at `06:52` (`52 min`,
  `48%`), and returned SBU (`06:52:06`). Eight minutes later, `07:00` read live
  `47%` (`>= 45%`), clamped a `3350 W` spike (`2.0x` the `1664 W` 80th
  percentile) to the `1400 W` hourly median (N26), projected `42% < 45%`, and
  started a second hold (`07:00`–`07:27`, `47% -> 50%`, target `49.66%`) — two
  holds / four mode writes in 87 minutes, arriving at `50%` at `08:00` (`+5`
  above `45%`), whereas the no-hold counterfactual from `47%` at `07:00` was
  about `45%` (`~0.62 kWh` / `2.1` points net drain before PV crossed load at
  `07:52`). N29 Option 2 was simulated on `06:30`/`06:40` under-threshold starts
  (which finish past `07:00`); from `06:00`, any `start_soc >= threshold - 4%`
  finishes before `07:00` at `threshold + 3%`, which is below `07:00`'s
  `threshold + 1h_drain` (`~4.7%`), virtually guaranteeing a second hold.
- Decision, 2026-11-30: leave N29 as shipped at the owner's direction. One
  occurrence followed a `-21.6%` overnight load outlier (`2233 W` vs `1750 W`),
  the second hold was bounded and safe (`27 min`, cut started at `50%`), and
  raising early headroom to `+5%` would add ~`0.6 kWh` of grid on ordinary
  `06:30`/`06:40` starts where `+3%` already clears `07:00` in one hold.

### N22. End the night-plan horizon at PV takeover, not astronomical sunrise

- Status: **closed 2026-11-24, verdict "no horizon offset"**. Reopen only if a
  cut morning drains through the cut with PV below load for hours, or if a
  normal cut starts more than three points below the threshold with the plan
  target met at sunrise.
- Why the verdict supersedes the original done condition: that condition asked
  for a normal cut-morning inside a point of the threshold with the target met,
  then an overcast cut-morning read. The first half happened twice (2026-11-21
  and 2026-11-22 both started at 44 against a 40% threshold and a 43% morning
  target); the second never happened and now looks unobservable — all seven
  cut mornings read so far were
  PV-positive through the cut, on 2026-11-23 by 2200 W at 08:09 under a 100%
  cloud forecast. The first morning since N19 to start under the threshold
  (2026-11-24 at 38%) missed its target because the pack was full at window
  end and the night load ran 1948 W against 1698 W planned, not because the
  horizon ended too early: at that drain the 48% target needed 107.5% at window
  end. A horizon offset therefore has no case to answer, and the evidence
  below stands as the record.
- Read, 2026-11-24 verdict read (seventh cut morning): the sunrise target was
  unreachable, the cut started 2 points under, and PV covered it within two
  minutes — the fifth consecutive PV-positive cut and the strongest evidence
  that the carry hour, not the horizon, is the right place to spend margin.
- Why: the reserve plan targets SOC at sunrise, but the battery keeps carrying
  the house until PV covers the load. On 2026-11-20 (sunrise 06:36, normal,
  dry-season threshold 40) PV rose 6 W at 06:28 to 1160 W at 07:28 against
  1.2-1.3 kW of load; the crossover was about 07:35, 59 minutes after sunrise,
  and SOC fell 58% to 54% across that hour (4 points, 1.2 kWh). The 3-point
  headroom in the 43% target is calibrated to exactly that: a met target reads
  39% at 07:35, then PV gives back about a point before 08:00 (SOC 54 to 55
  from 07:35 to 07:58), so the cut starts at 40 - at the threshold, as designed.
  Moving the horizon to +60 minutes would raise the target to about 48 and the
  cut start to about 45, buying 1.5 kWh overnight for margin that PV provides
  free 25 minutes later. The N12 mornings that started at 39-41% predate N19's
  sunrise-target change, when the plan did not size to the next morning's
  preserve threshold at all (`AUTO_TOPUP_TARGET_SOC` is unset, so the floor was
  the 20% BMS cutoff), so they are not evidence for a higher horizon; and the
  band already overplans by 15-20 points, which is why today arrived at 54-55
  rather than 39.
- Remaining question: on a rainy/cloudy cut-day the dip is larger (6-8 points)
  and PV gives back less during the cut. The 45% dry-season threshold and N20's
  last pre-cut hold are the current cover, and N20's hold sizes only to the
  drain up to the cut start, not the drain during it.
- Partial answer from the retained window, 2026-11-20: both measured cut
  mornings were PV-positive, so a 35% arrival would have sufficed. On 11-18
  (rainy/cloudy, 45% threshold) the cut started at 41%, dipped to 40% between
  08:26 and 08:41, then climbed to 57% by 11:11; on 11-19 it started at 44% and
  climbed straight away to 69% by 10:54. PV ran 2.5-5.4 kW against 1.0-1.4 kW
  of load, and the deepest cloud pass (09:26-09:41 on 11-18) still held SOC
  flat with 1.1-1.4 kW of PV. So the 40% threshold's five points are insurance
  against a fully overcast or unscheduled cut, worth roughly the 1.5 kWh they
  cost - not the main lever on grid use, which is the band's 15-20 point
  overshoot (the hourly plan halves it, and the full-charge clamp bounds what
  that saves on any given window).
- Read, 2026-11-20 (third normal cut-morning): the cut started between
  07:58-08:01 at 55%, not 40-42. The horizon is not the cause: the 00:00 plan
  sized to 86% at sunrise, the 00:59 top-up hit 86 exactly, and the battery
  then carried the house to 55% at dawn. The miss is the load estimate — the
  plan used 2028 W (the bands) against an actual ~1.6 kW from 01:00 to 08:00,
  so it arrived ten to twelve points above the 43-45 target. N17's hourly
  planning deployed at 09:47 that day, so the 18:00 plan that evening is the
  first hourly-profile plan; read the next arrival against this 55% band-era
  baseline.
- Weather-category flip, 2026-11-20: the 06:00-07:00 preserve rows used the
  normal 40% threshold and the 08:40 Now card still read 40, while the
  11:00-onward rows and the same dashboard read rainy/cloudy 45%
  ("max cloud 59%, rain 2.2mm"). The day turned sunny, so the lower morning
  figure cost nothing; an overcast day whose category only firms up after the
  cut would have been planned five points light. Read a past cut morning's
  category from the audit rows of that morning, not the midday dashboard.
- Read, 2026-11-21 (fourth normal cut morning, second hourly-profile arrival):
  the cut started between 07:55-08:10 at 44%, four points above the 40
  threshold. Sunrise arrival was 46-47 (47 at 06:10, 46 at 06:40, 45 at 06:55,
  44 at 07:55 and 08:25) against the 43 target, so the target was met and
  overshot by 3-4 rather than landing on it; PV hit 1913 W by 07:55 against
  1038 W of load and discharge fell to 334 W, so nothing drained across the
  carry hour. Counterfactual on the night's own numbers: the 18:00 plan sized
  140 min against a 1826 W hourly-profile load to fill 86% to 100%, and the
  measured discharge from the 20:21 window end to sunrise was 99% to 49% in
  9.57 h, about 1568 W. Re-running the same plan at 1568 W still asks 86% to
  reach 43% at 06:37 against 12.62 h of load, which is 12.9 kWh available
  against 19.8 kWh of demand, a 6.9 kWh (23 point) deficit — still beyond 100%.
  So both the planned and the measured load sit on the clamp, the window could
  not have charged less, and there is no avoidable charge to remove here; the
  4-point overshoot at the cut is the clamp plus a load estimate about 17%
  high, not the horizon. Ignore this morning for the horizon question.
- The hourly plan improved arrival at the same 18:00 horizon: 46-47 at sunrise
  on 11-21 against 54-61 over 06:00-07:55 on 11-20, with the planned load down
  from the band's 2028 W to 1826 W. Two nights only, and both clamp-bound, so
  it is direction, not evidence for a further change.
- Read, 2026-11-22 (fifth normal cut morning, first weekend night since N17,
  and the second band-planned night whose completion target stayed under 100%):
  the 18:00 window asked 244 min from 73% to a 98.5%
  completion target on a 2124.5 W weekend-band load (`weekend history (last 4
  of 9 nights)`) at a 1881.7 W learned rate, and closed `topup-target-reached`
  at 22:02 after 242 min at 100% on a 2009 W implied rate. The morning read 50%
  at 06:00 and 44% at 07:00, so the arrival sat 15 points above the 35% sunrise
  target and 12 above the 38% the plan sized to (35 plus 3 headroom).
  Counterfactual on the night's own numbers: discharge from the 22:02 window
  end to 06:00 was 50 points in 7h58m, 1882 W, and the same plan run at 1882 W
  asks 211 min to the same 38% target, completing at 95.0% and arriving at
  38.1%. So 33 minutes, about 1.0 kWh of grid, were avoidable on this night and
  the whole gap is the band's 13.4% load overestimate. This is the same shape
  as 2026-11-20, the other band-planned night that ended under 100% — there
  the weekday bands planned 2028 W against about 1.6 kW and the arrival landed
  12 points over its 43-45 target — so the band error is a second sample of a
  known direction, not a new failure.
- The replacement basis is already measured: the weekend hour-of-day profile
  qualified between that plan and this read (four weekend dates inside the
  8-day window now, two at 18:00 yesterday) and reads 21.0 kWh, 1750 W over
  12 h from 18:00. The same arithmetic on it asks 191 min, completes at 92.9%,
  and against the night's actual 1882 W drain would have arrived at 33.8% —
  six points *below* the 40% threshold. The band's +13.4% and the profile's
  -7% bracket the night, so this one night justifies no basis change either
  way; tonight's 18:00 plan is the first weekend night sized by the profile
  and is the read to judge it on, with N20's last-job hold as the cover if it
  lands low.
- Fourth consecutive evening plan quoting `morning_target_soc=35` against the
  morning's 40. Here the completion target stayed under the ceiling (98.5%),
  so the gap shows in the window length: sizing to 35 plus headroom asked 244
  minutes where a 40-based plan asks 263 and ends at 100%. The under-shoot
  therefore removed 19 minutes of charge in the unsafe direction — this
  morning the band's overestimate covered it, a tighter night arrives under
  the threshold.
- Read, 2026-11-23 (sixth cut morning read, second night sized by the hour-of-day
  profile and the first weekend night, rainy/cloudy category at a 45%
  threshold): the 18:00 plan asked 365 min from 49% to an 88.54% completion
  target on a 1866 W load (`hourly profile median (weekend, 12.62h)`) at a 1950
  W learned rate, and quoted `sunrise_target_soc=45` — the same threshold the
  morning used, so the evening/morning category flip of 2026-11-20 is gone for
  this night. The plan is internally consistent: 39.54 points in 6h05m at 1950
  W, then 6h31m of drain to 06:37 leaves 48.0, the 48 target (45 plus 3
  headroom). It closed `topup-expired` at 00:06 after 366 min at 87%, 1.54
  points short on a 1869 W implied rate against 1950 planned (4% low, worth
  exactly those 1.5 points). The drain from 00:06 (87%) to 06:37 (52.2%) was
  34.8 points in 6h31m, 1602 W — 14.1% below the 1866 W the plan used — so the
  morning arrived at 52: four points over the 48 target, seven over the
  threshold.
- Counterfactual on the night's own numbers: the same window run at 1602 W
  needs an end SOC of 82.8% (48 plus 6h31m of drain), not 88.54 — 5.7 points,
  1.7 kWh of battery, 55 minutes of window at the implied 1869 W rate, about
  2.0 kWh of grid — and it would have arrived at 48.0% at 06:37. Unlike
  2026-11-21 this night was not clamp-bound, so the whole gap is the load
  estimate. Where 1866 W came from: the all-day hourly medians over 00:00-06:37
  average 1671 W, and the weekday/weekend split lifts the profile's own
  12-hour night about 6% (20.5 to 21.8 kWh), which is most of the distance to
  1866 W; the night then also ran below even the all-day medians (03:00-04:00
  at 1200 W), so the uplift and a quiet night compounded.
- Not evidence on the horizon itself: the cut started at 56%, eleven points
  above the threshold, because the 07:00 pre-cut job held on a 4611 W transient
  sample (N26); sunrise was 52. On the overcast branch this is the fourth
  consecutive PV-positive cut — the forecast was rainy/cloudy (cloud 100%, rain
  0.5 mm) yet PV ran 2200 W at 08:09 and 2862 W at 08:24 against 1.2-1.4 kW of
  load, and SOC rose 56 to 58 through the cut's first 25 minutes — so it still
  does not answer whether the horizon should scale with the category.
- Gate count: two hour-of-day-profile nights now point the same way (2026-11-21
  arrival +3.5 points, clamp-bound with no avoidable charge; tonight +4 points
  with 55 minutes avoidable) against the band's 2026-11-22 (+12 points, 33
  minutes), so the three-comparable-outcome gate stands at 2/3 and no basis
  change is proposed.
- Read, 2026-11-24 (seventh cut-morning read, third night sized by the hour-of-day
  profile, normal category at a 40% threshold — the first cut morning since N19
  to start under its threshold with the sunrise target missed): the 18:00 plan
  asked 170 min from 85% to a 100% completion target on a 1698 W load
  (`hourly profile median (weekday, 12.63h)`) at a 1950 W learned rate and
  quoted `sunrise_target_soc=45`; its own arithmetic wanted 103.4% at window
  end, so it clamped. It closed `topup-expired` at 20:51 after 171 min at 99%,
  one point short on a 1474 W implied rate against 1950 planned (24% taper).
  The night then drained at a mean 1948 W — 98% at 21:00 to 41% at 05:47 is 57
  points in 8.78 h, and the sampled `discharge_w` mean 1996 W, median 1950 W —
  against the 1698 W planned, so sunrise read about 36% against the 43.5 the
  same window should have produced and the 48 target it sized to. The plan was
  12.8% low on load (1948 W measured against 1698 W), which cost 7.5 of the
  twelve missing points. Counterfactual on the night's own
  numbers: the same plan at 1948 W asks 208 min (window to 21:28) and still
  clamps at 100%, because a 48% arrival needs 107.5% at window end, and arrives
  40.5% at 06:37 — so a correct estimate closes about four and a half points and
  the remaining 7.5 are the 100% ceiling, not the horizon. Arriving at 48 from
  an 18:00 start on a 1948 W night would need the window held to about 22:38
  (278 min, about 4 kWh more grid than the 171-minute run) to keep 3.6 kWh of
  battery the outage did not need; not proposed.
- This morning says nothing about the horizon itself: the cut started at 38%
  after the 06:30 hold completed on the bare threshold (N5 read), and PV was
  already 2000 W against 1003 W of load at 08:02, charging 911 W, so the two
  missing points cost nothing measurable. The night was capacity-bound, not
  horizon-bound: 12.63 h at 1.95 kW is 24.6 kWh against a 30 kWh pack entered
  at 85%.
- Gate count, 2026-11-24: three comparable hour-of-day-profile outcomes now
  bracket in both directions — the 2026-11-20 night at 1826 W planned against
  about 1568 W measured (+16.4%), the 2026-11-22 night at 1866 W against
  1602 W (+16.5%), and tonight at 1698 W against 1948 W (-12.8%) — while the
  band night of 2026-11-22 read +13.4%. No direction is stable, so no estimate,
  threshold or horizon change is proposed and the gate stays at 3/3 with no
  consistent sign.
- Read, 2026-11-26 (reopen conditions not fired): the 18:00 plan asked 253 min
  from 65% to a `92.33%` completion target on a `1755 W` load (`hourly profile
  median (weekday, 12.65h)`), sizing to `43%` at sunrise (`40` plus 3 headroom),
  and closed `topup-target-reached` at 22:14 at 92% on a 1914 W implied rate
  against 1950 planned — unclamped. The night drained 92% at 22:14 to 44% at
  06:41 (sunrise 06:39), 48 points in 8.45 h, about 1704 W, so the estimate was
  3% high and the arrival landed one point over the plan's 43. This is the
  closest arrival on record and adds a fourth hourly-profile outcome inside the
  existing ±17% spread; no change proposed.
- Read, 2026-11-27 (reopen conditions not fired): the 18:00 plan asked 342 min
  from 47% to an unclamped `83.97%` completion target on a `1769 W` load
  (`hourly profile median (weekday, 12.65h)`), sizing to `43%` at sunrise (`40`
  plus 3 headroom), and closed `topup-target-reached` at 23:43 (`343 min`,
  `83%`, `1890 W` implied rate against `1950` planned). Overnight drain from
  23:43 (`83%`) to sunrise 06:39 (`45%` at 06:36) was 38 points in 6.93 h, about
  `1644 W`, so the estimate was `+7.6%` high and sunrise landed `+2` points over
  the `43%` target (counterfactual at `1644 W`: `81.0%` end SOC, ~28 min / ~1.0
  kWh grid). Fifth hourly-profile outcome inside the existing ±17% spread; no
  change proposed.
- Read, 2026-11-28 (reopen conditions not fired): the 18:00 plan asked `204 min`
  from `76%` to an unclamped `98.1%` completion target on a `1786 W` load
  (`hourly profile median (weekday, 12.67h)`), sizing to `43%` at sunrise (`40`
  plus 3 headroom), and closed `topup-target-reached` at `21:22` (`202 min`,
  `99%`, `2050 W` implied rate against `1950` planned). Overnight drain from
  `21:22` (`99%`) to sunrise `06:40` (`66%` at `06:41`) was `33` points in
  `9.30 h`, about `1065 W`, because `00:00`–`06:40` ran an unusually quiet
  `711–856 W` (well below the 14-day hourly 20th–80th band of `1189–1972 W`), so
  sunrise landed `+23` points over the `43%` target. Counterfactual on the
  night's own post-window drain (`1065 W`): `76%` at `21:22` already covers
  `33` points to `43%`, so the overshoot is a one-off quiet-night load outlier
  rather than a systematic estimate bias; no change proposed. The `08:00` cut
  (off between `07:56`–`08:11`, starting `61%`→`60%`) is the first genuinely
  overcast cut observed (`rainy/cloudy`, `91%` cloud): PV ran `381–511 W`
  against `878–1714 W` load through `08:50` (`58%` SOC, `-3` points in 50 min),
  still 13 points above the `45%` threshold; reopen condition not fired.
- Read, 2026-11-29 (reopen conditions not fired; early `06:44` pre-cut read,
  completed 2026-11-30):
  the Saturday `18:00` plan asked `162 min` from `90%` to a clamped `100%`
  completion target on a `1795 W` load (`hourly profile median (weekend,
  12.67h)`), sizing to `48%` at sunrise (`45` plus 3 headroom). The battery hit
  `99%` by `19:42` and held AC bypass to `20:43`, closing `topup-expired`
  (`163 min`, `99%`, `995 W` implied rate against `1950` planned). Overnight
  drain from `20:43` (`99%`) to sunrise `06:40` (`50%` at `06:40`, `49%` at
  `06:44`) was `49` points in `9.95 h`, about `1477 W` (`+21.5%` estimate error
  from a quiet `21:00–01:30` stretch at `~1.0–1.2 kW` followed by `~1.7–2.0 kW`),
  landing `+2` points over the `48%` target. Counterfactual at `1477 W`: still
  clamps at `100%` and asks `139 min` from `99%` (`126 min` from `100%`),
  ~`23–36 min` shorter (~`0.7–1.1 kWh` grid); no change proposed. The `08:00`
  cut (`08:03`–`08:18`) started at `50%`→`51%` after a `32 min` `07:00` hold,
  with PV already positive at `08:03` (`2283 W` vs `1772 W`).
- Read, 2026-11-30 (reopen conditions not fired): the Sunday `18:00` plan asked
  `316 min` from `57%` to an unclamped `91.14%` completion target on a `1750 W`
  load (`hourly profile median (weekend, 12.67h)`), sizing to `48%` at sunrise
  (`45` plus 3 headroom), and closed `topup-target-reached` at `23:17`
  (`317 min`, `92%`, `1988 W` implied rate against `1944.5 W` planned).
  Overnight drain from `23:17` (`92%`) to `06:00` (`42%`, when `preserve-battery`
  switched) was `50` points in `6.72 h`, about `2233 W` SOC-implied (sampled
  mean load `2183 W`, mean `discharge_w` `2341 W` across 26 readings, running
  above the 14-day hourly 80th percentiles all night), so the estimate was
  `-21.6%` low — symmetric with yesterday's `+21.5%` — and `02:20` (`69%`)
  skipped (`topup-skipped-short`, `2.7 min < 20 min`). Exact unclamped
  counterfactual at `2233 W` / `1988 W` rate from `57%`: `364 min` (`48 min`
  longer, `97.2%` end SOC, ~`1.6 kWh` more grid) arrives at `48.0%` at `06:40`
  and avoids both morning holds (`79 min` / ~`2.7 kWh`). Back-to-back weekend
  nights missing by `+21.5%` and `-21.6%` is a variance floor, not a
  directional signal; no estimate change proposed. The `08:00` cut
  (`07:52`–`08:07`) started at `50%` with PV already positive (`1555 W` vs
  `1308 W` at `07:52`).
- Read, 2026-12-01 (reopen conditions not fired): the Monday `18:00` plan asked
  `249 min` from `71%` to an unclamped `97.97%` completion target on a `1757 W`
  load (`hourly profile median (weekday, 12.68h)`), sizing to `48%` at sunrise
  (`45` plus 3 headroom), and closed `topup-target-reached` at `22:10`
  (`250 min`, `97%`, `1873 W` implied rate against `1950 W` planned). Overnight
  drain from `22:10` (`97%`) to sunrise `06:41` (`42%`) was `55` points in
  `8.52 h`, about `1937 W` SOC-implied (sampled mean load `1829 W`, mean
  `discharge_w` `1964 W` across 34 readings), so the estimate was `-9.3%` low
  and sunrise landed `-6` points under the `48%` target (`42%` vs `48%`). Exact
  counterfactual at `1937 W` / `1873 W` implied rate from `71%`: `278 min`
  (`29 min` longer, `99.9%` end SOC, ~`0.9 kWh` more grid) arrives at `48.0%`
  at `06:41` (`46.9%` clamped at `100%` in `268 min` at the planned `1950 W`
  rate). Inside the existing two-sided variance spread; no estimate change
  proposed. The `08:00` cut (`08:04`–`08:19`) started at `48%` after one
  `07:00`–`07:55` hold (`41% -> 47%`, no-hold counterfactual ~`36–37%`), with PV
  already covering load at `08:04` (`1127 W` vs `1099 W`).
- Read, 2026-12-02 (reopen conditions not fired; early `07:49` pre-cut read):
  first night under N30's `35%` dry-season `normal` threshold. The Tuesday
  `18:00` plan asked `185 min` from `76%` to an unclamped `95.18%` completion
  target on a `1787 W` load (`hourly profile median (weekday, 12.68h)`), sizing
  to `38%` at sunrise (`35` plus 3 headroom), and closed `topup-target-reached`
  at `20:57` (`177 min`, `96%`, `2035 W` implied rate against `1874.4 W`
  planned). Overnight drain from `20:57` (`96%`) to sunrise `06:41` (`36%` at
  `06:37`–`06:40`) was `60` points in `9.73 h`, about `1850 W` SOC-implied
  (sampled mean load `1794 W`, mean `discharge_w` `1927 W` across 39 readings),
  so the estimate was only `-3.4%` low and sunrise landed `-2` points under the
  `38%` target (`+1` above the `35%` threshold). Exact counterfactual at
  `1850 W` / `2035 W` implied rate from `76%`: `186 min` (`+9 min`, `97.0%` end
  SOC, ~`0.6 kWh` more grid) arrives at `38.0%` at `06:41` (`194 min` / `96.2%`
  at the planned `1874.4 W` rate). Well inside the existing two-sided variance
  floor; no estimate change proposed. The `08:00` cut had not started yet at
  `07:49` (`39%` SOC after the `07:00`–`07:37` hold); complete cut-start SOC
  and PV crossover on tomorrow's read.
- Original steps, closed unfinished: confirm the cut-start arithmetic on two
  more normal mornings, then read an overcast cut-morning and choose between a
  category-scaled horizon (rainy/cloudy +90), a lower normal threshold, or
  leaving both alone. The overcast read never arrived; the answer is "leave
  both alone", and N5 stays the cover for the one morning that started low.

## Standing Watches

Shipped or answered work whose acceptance condition is a live observation, not
a code change. These stay here instead of Next Up because they carry no task
until their watch fires; a firing watch becomes a new N-item with the read that
fired it. Keep the N-numbers so older notes still resolve.

### N37. Verify clamped overnight recency blend on live nights

- Status: shipped 2026-12-20 (PR #175; `AUTO_TOPUP_RECENCY_BLEND_WEIGHT=0.5`,
  ratio clamped `0.75-1.30x`, effective multiplier `0.875-1.15x`), **watch
  satisfied and closed 2026-12-23** (3 of 3 live nights verified across
  downward, upward, and upper-clamp adaptation).
- Why / Evidence: causal backtest over 24 nights (`2026-11-12`..`2026-12-20`,
  38 complete nights total) showed `prev 00:00-06:00` vs `tonight 00:00-06:00`
  has `r = +0.442` because hot/quiet AC nights come in multi-night streaks.
  Blending the previous completed `00:00-05:59` load ratio at `w=0.50` into the
  14-day hourly median reduced sunrise MAE from `10.7%` to `8.3%`, shrank
  P10–P90 spread from `13.5–49.5%` to `15.0–40.4%`, cut `>40%` overshoots
  (`8 -> 3`) and `<25%` shortfalls (`7 -> 6`), and stayed grid-neutral (`13.49`
  vs `13.63 kWh/night`).
- Night 1 read, 2026-12-21 (`estate-24h`, `morning-watch` clean, `30%` sunrise
  target): `18:00` logged `hourly profile median (weekend, 12.85h; recency
  x0.91)` (`1563 W`, trimming `-9%` after 12-20's `1273 W` quiet night) and
  finished `59% -> 80%` (`197/237 min`, `implied_rate_w=1920 W`; `21:17` SBU
  retry succeeded at `21:18`). Load then stepped back up (`2.3-2.5 kW` through
  `01:30`, `00:00-06:00` mean `1842 W`): a `00:00` reserve window (`53 min`,
  `1498 W`, `recency x0.91`) set `Utility first` while `grid_v=216 V` but the
  inverter did not close its AC relay (`grid_w=0`, draining `58% -> 50%`); the
  `01:40` reserve window (`84 min`, `1465 W`, `recency x0.90`, target `51.5%`)
  closed the relay (`grid_w=4.4 kW`) and finished `44% -> 52%` at `02:57`
  (`77/84 min`, `implied_rate_w=1872 W`). Post-window (`02:57-06:55`) measured
  `1468 W` mean load / `1433 W` mean discharge vs `1465 W` planned, arriving at
  sunrise (`~06:52`) at `32%` (`+2` over `30%` target). All `03:00-05:40`
  checks skipped cleanly under N36 (`topup-skipped-profile`), and tonight's
  dashboard card already adapted upward to `recency x1.06`.
- Night 2 read, 2026-12-22 (`estate-24h`, `morning-watch` clean at `35%`, `30%`
  sunrise target): `18:00` logged `hourly profile median (weekday, 12.85h;
  recency x1.06)` (`1826 W`, target `79.6%`, `311 min`) and finished early
  `52% -> 80%` at `22:32` (`272/311 min`, `implied_rate_w=1854 W`), returning
  cleanly to `SBU priority`. Overnight load then ran much hotter than plan
  (`22:35-05:00` mean `2432 W` load / `2593 W` battery discharge, `+33%` /
  `+42%` over plan; `00:00-06:00` mean `2314 W`). `00:40-02:00` skipped as
  `topup-skipped-short` (`1.1-15.7 min < 20 min`), `02:20` (`49%`, `40 min`)
  and `02:40` (`47%`, `41 min`) skipped as `topup-skipped-sunny` (`solar 5.1
  kWh/m² >= 4`), and `03:00-05:40` skipped under N36 (`topup-skipped-profile`).
  Because Guard did not run a second window, the battery hit the inverter's own
  `~25%` SBU low-SOC fallback between `05:10` (`26%`) and `05:25` (`27%`),
  causing the inverter to AC-charge/bypass from `~05:15` to `~07:15` (`8.5 kWh`
  grid, `~25% -> 39%`; `35%` at `~06:48` sunrise, which is why `morning-watch`
  showed clean). One unscheduled midday grid blip `12:11-12:56` (`53% -> 54%`).
  Recency adapted cleanly to the `x1.15` clamp (`2156 W`) for tonight's plan.
- Night 3 read, 2026-12-23 (`estate-24h`, `morning-watch` clean at `34%`, `30%`
  sunrise target; watch closed): `18:00` logged `hourly profile median
  (weekday, 12.87h; recency x1.15)` (`2103 W`, target `84.047%`, `335 min`)
  and finished early `54% -> 85%` at `22:52` (`292/335 min`,
  `implied_rate_w=1912 W`), returning cleanly to `SBU priority`. Overnight load
  ran hotter still (`22:52-05:30` free-running mean `2542 W` load / `2613 W`
  discharge, `+21%` / `+24%` over plan; `00:00-06:00` mean `2521 W`).
  `02:00-02:40` skipped as `topup-skipped-short` (`3.0-11.3 min < 20 min`) and
  `03:00-05:40` skipped under N36 (`topup-skipped-profile`). The battery
  reached the inverter's own `~25%` SBU low-SOC fallback between `05:25`
  (`28%`) and `05:40` (`26%`, `grid=4641 W`), AC-charging/bypassing
  `~05:35-07:05` (`6.3 kWh` grid, `26% -> 35%`; `34%` at `~06:54` sunrise).
  Counterfactual: `recency x1.15` added `+6` points of evening charge over the
  unblended median (`~1829 W` / `~78%` target), delaying fallback by ~`45 min`
  and cutting fallback grid from Night 2's `8.5 kWh` to `6.3 kWh` despite
  `+200 W` higher overnight load; eliminating fallback altogether at `2613 W`
  discharge would have required a `~100%` clamped charge (~`+4.5 kWh` evening
  grid), so no clamp change is proposed. Two brief unscheduled midday grid
  blips (`10:41-11:11`, `27% -> 26%`; `11:26-11:56`, `27% -> 27%`) stayed above
  the `25%` guard before midday PV recovered SOC to `39%`. Tonight's dashboard
  plan stays at `recency x1.15` (`2225 W`).

### N34. Replace the daily manual morning read with automated watch triggers and a weekly read

- Status: shipped 2026-12-04 (PR #164, read-only; changes no inverter mode
  timing), **watch satisfied and closed 2026-12-07**.
- Why: the daily manual read existed to verify each tuning change (N17–N33) on
  the next morning. By 2026-12-04 Next Up was empty, N26, N28 and N32 were
  closed, N30 had 2 of its 3 qualifying mornings, and N5, N29 and N31 were
  waiting on rare events. The owner skipped that morning's read and asked
  whether a daily read was still needed.
- Shipped: `growatt_guard/morning_watch.py` adds the `morning-watch` command,
  run by a shared `12:20` cron job (`--notify`). This is after the latest
  morning window of any profile, so it is profile-independent. It reads only
  `logs/mode_decisions.csv` and `logs/dashboard_metrics.jsonl`, from noon the
  day before to the end of the morning window. It posts one Discord embed only
  when a condition fires, once per day (`state/morning_watch.json`). The
  triggers are:
  - N5: a `topup-complete-deferred` row, with the next `return-sbu` outcome.
  - N29: two or more preserve `switch-to-utility` holds in the three hours
    before the cut.
  - N30: the SOC at the scheduled start, or at the first observed off reading,
    below the threshold the last pre-cut job used.
  - N31: on a sunny-threshold morning, the same under-threshold cut start with
    PV below load for `30 min` or more during the cut.
  - Sunrise: SOC more than 3 points under the plan's `sunrise_target_soc`,
    only when the plan's completion target was not clamped at `100%`. Sunrise
    time is taken from the plan row's `h to sunrise`, so this needs no weather
    call.
  - Lock-skip: a lock-skipped `return-sbu` or `watchdog-sbu` with no SBU
    confirmation within 15 minutes.
- Narrowed from the task as written, after replaying 2026-11-20 to 2026-12-04
  from production history:
  - Every `topup-skipped-short` (sub-20-minute plans) and every lock-skip of
    `topup-complete-check` or `preserve-battery` was routine, so they are not
    reported.
  - The one SBU lock-skip (2026-11-23 `07:55`) was followed 7 s later by the
    lock holder's own `switch-to-sbu`. That is why the 15-minute confirmation
    window exists.
  - N31 follows its own reopen wording (cut under the sunny threshold and PV
    below load), not "PV below load" alone. 2026-11-27 started at `40%`
    against `35%` and was safe.
  - The Growatt cloud failure streak is not repeated here because it already
    alerts on its own.
  - Replay result: of the 15 mornings, 3 fired, and all 3 matched events the
    manual reads had recorded: 11-24 N30 (`38%` vs `40%`), 11-25 N29 and N30
    (two holds, `38%` vs `40%`), and 11-30 N29 (the N33 double hold). The other
    12, 2026-12-04 included, were clean.
- Cadence: `AGENTS.md` "Picking Up Work" and the `growatt-morning-read` skill
  now run the manual read in three cases: when `morning-watch` posts, on the
  morning after a mode-timing change ships, or once a week to check for drift.
- Done when: the release with `morning-watch` is deployed, `install_cloud_cron.sh`
  has installed the `12:20` job, and the first scheduled run has written
  `state/morning_watch.json` for its date. A clean morning should show
  `"fired": []` and no Discord post.
- Watch closed, 2026-12-07: release `6e552e467479` is deployed, `20 12 * * *`
  `run-scheduled morning-watch` is installed in cron (`CRON_TZ=Africa/Lagos`),
  and `state/morning_watch.json` records the first scheduled run on `2026-12-06`
  at `12:20` local (`2026-12-06T11:20:02+00:00`) with `"fired": []` and
  `"sent": null` (no Discord post). Replays of `2026-12-04`, `2026-12-05`,
  `2026-12-06`, and `2026-12-07` are all `Clean: no watch condition fired`, and
  `health-check` is all `[OK]`.

### N30. Lower dry-season `normal` preserve threshold from 40% to 35%

- Status: shipped 2026-12-01 at the owner's direction (`DRY_SEASON_THRESHOLDS["normal"]`
  `40.0 -> 35.0` in `growatt_guard/weather.py`, keeping `rainy/cloudy` at `45.0`);
  **watch satisfied and closed 2026-12-07** (3 of 3 post-deploy `normal` `35%`
  mornings clean).
- Why / Evidence: owner preference (2026-11-25) is comfortable arriving around
  `35–38%` at 08:00 on normal dry-season mornings to buy less overnight grid
  (~`1.5 kWh`/night on unclamped nights) rather than paying for extra morning
  margin, because morning sun routinely takes over by ~08:00. Eight consecutive
  measured cut mornings through 2026-11-25 (including a 100% cloud forecast on
  2026-11-23) were PV-positive at or right after 08:00. With N28 now reading
  tomorrow morning's weather window directly, `DRY_SEASON_THRESHOLDS["normal"]`
  (`40%`) actually governs unclamped evening plans instead of clear-evening
  `35%` noise; wait until N28's three-evening watch settles so the baseline is
  clean before changing a threshold.
- Steps:
  1. During the morning reads over N28's three-evening watch, record sunrise
     SOC, 08:00 SOC, morning hold count (N29), and PV crossover time.
  2. Once N28 has three clean reads, present the counterfactual (expected 08:00
     arrival and grid saved if `DRY_SEASON_THRESHOLDS["normal"]` moves from
     `40.0` to `35.0`, keeping `rainy/cloudy` at `45.0`) and ask the owner for
     go-ahead.
  3. On go-ahead, change `DRY_SEASON_THRESHOLDS["normal"]` in
     `growatt_guard/weather.py` in a single PR with updated unit tests.
- Step 1 record, 2026-11-26 (N28 evening 1 of 3, normal `40%`): sunrise
  (`06:39`) SOC `44%` at `06:41`; `08:00` SOC `45%` after one hold; morning hold
  count `1` (`07:00`–`07:32`, two mode writes); PV crossed load between `07:41`
  (`1437 W` vs `1800 W`) and `07:56` (`1887 W` vs `1135 W`). No-hold
  counterfactual at `08:00` is about `38.6%` (see the N26 read), so on this
  morning a `35%` normal threshold would have cleared the `07:00` job and saved
  the hold (about `2 kWh` of grid) as well as roughly `1.5 kWh` of evening
  charge.
- Step 1 record, 2026-11-27 (not counted — sunny `35%` under N31): sunrise
  (`06:39`) SOC `45%` at `06:36`; `08:00` SOC `40%` with `0` morning holds; max
  cloud at `07:00` was `31%` (`0.2 mm` rain), so N31 classified the morning as
  `sunny`, not part-cloud `normal`. Clouds thickened after the cut (`08:28`
  health check read `normal` at `60%` max cloud, `0.3 mm`), holding PV at
  `534–651 W` below `731–1095 W` load through `08:28` (`39%` SOC).
- Step 1 record, 2026-11-28 (not counted — `rainy/cloudy` `45%`): sunrise
  (`06:40`) SOC `66%` at `06:41`; `08:00` SOC `61%` (`60%` at first off reading
  `08:11`) with `0` morning holds; max cloud at `07:00` was `91%` (`1.0 mm`
  rain). PV stayed at `381–511 W` below `878–1714 W` load through `08:50`
  (`58%` SOC).
- Step 1 record, 2026-11-29 (not counted — `rainy/cloudy` `45%`): sunrise
  (`06:40`) SOC `50%` (`49%` at `06:44`); `08:00` cut (`08:03`–`08:18`) SOC
  `50%` before / `51%` at first off reading after `1` morning hold
  (`07:00`–`07:32`, `48% -> 51%`); max cloud `93%` (`0.3 mm` rain). PV crossed
  load between `07:48` (`1168 W` vs `1737 W`) and `08:03` (`2283 W` vs `1772 W`,
  charging `444 W`).
- Step 1 record, 2026-11-30 (not counted — `rainy/cloudy` `45%`): sunrise
  (`06:40`) SOC `46%` (in Utility hold from `42%` at `06:00`); `08:00` cut
  (`07:52`–`08:07`) SOC `50%` before / `50%` at first off reading after `2`
  morning holds (`06:00`–`06:52` and `07:00`–`07:27`, tracked in N33); max cloud
  `84%` (`1.3–1.4 mm` rain). PV crossed load between `07:37` (`653 W` vs
  `866 W`) and `07:52` (`1555 W` vs `1308 W`, charging `174 W`).
- Step 1 record, 2026-12-01 (not counted — `rainy/cloudy` `45%` at `07:00`
  after `normal` `40%` at `06:00`–`06:40`): sunrise (`06:41`) SOC `42%`; `08:00`
  cut (`08:04`–`08:19`) SOC `48%` before / `48%` at first off reading after `1`
  morning hold (`07:00`–`07:55`, `41% -> 47%`); max cloud `43%` (`0.3 mm` rain)
  at `06:00`–`06:40` flipping to `98%` (`0 mm` rain) at `07:00` as `11:00`
  entered the 4-hour forecast window. PV crossed load between `07:49` (`498 W`
  vs `1570 W`) and `08:04` (`1127 W` vs `1099 W`, `37 W` net discharge), and
  was strongly PV-positive by `08:19` (`2542 W` vs `935 W`, charging `1497 W`).
- Post-deploy watch read 1 of 3, 2026-12-02 (early `07:49` pre-cut read;
  part-cloud `normal` `35%`, release `05a00012d65b`): Tuesday `18:00` plan
  quoted `morning_target_soc=35` and all four morning preserve rows
  (`06:00`–`07:00`) read `normal` `35%` (max cloud `44%`, rain `0.2 mm` at
  `06:00`–`06:40` and `0 mm` at `07:00`). Sunrise (`06:41`) SOC `36%`; `06:00`
  (`40%`), `06:30` (`37%`), and `06:40` (`36%`) all deferred cleanly; `1`
  morning hold ran (`07:00`–`07:37`, `34% -> 38%`, two mode writes). At `07:49`
  SOC was `39%` with `output=SBU priority [0]` still in inverter `Combine
  charge and Bypass` hysteresis post-return (`grid_w=3267`, `charge_w=2342`).
  `08:00` cut-start SOC and PV-crossover time pending; complete on tomorrow's
  read. Completed on 2026-12-03: the actual grid cut was late, `10:41`–`10:56`,
  with SOC `40%` before and at the first off reading; PV crossed load between
  `08:41` (`1284 W` vs `1336 W`) and `08:56` (`2332 W` vs `1346 W`, charging
  `901 W`). The scheduled `08:00` preserve start was `39%`, four points above
  `35%`; the late cut was already strongly PV-positive and did not test the
  low-margin branch.
- Overnight plan read, 2026-12-03: the Wednesday `18:00` plan asked `365 min`
  from `44%` to an unclamped `83.54%` completion target on a `1791 W` load
  (`hourly profile median (weekday, 12.7h)`) at `1950 W` planned rate, sizing
  to `48%` at sunrise (`45` plus 3 headroom). It closed `topup-target-reached`
  at `00:06` after `366 min` at `83%`, with a `1919 W` implied rate (`-1.6%`
  vs plan). Post-window sampled discharge averaged `1778 W` (`-0.7%` vs the
  `1791 W` estimate); SOC fell `83%` to about `48%` by `06:42`, meeting the
  target. No excess or shortfall to diagnose and no estimate change proposed.
- Post-deploy watch read 2 of 3, 2026-12-03: sunrise (`06:42`) SOC was about
  `48%` (`48%` at `06:37`); the `08:00` cut start was `44%` (`07:52`/`07:55`),
  nine points above `35%`, with `0` morning holds. The `06:00`–`06:40` rows used
  the sunny `35%` threshold (`52%`, `49%`, `48%`, all `no-change`), and `07:00`
  used `normal` `35%` (`46%`, projected `41%`, `no-change`). PV crossed load
  between `07:37` (`1276 W` vs `1602 W`) and `07:52` (`930 W` vs `1048 W`), and
  by `08:08` was charging `1692 W` (`2631 W` PV vs `862 W` load) at `44%` SOC.
  `supply-history` saw no grid outage in the scheduled window, so this was a
  clean preserve/return exercise, not a low-SOC outage test. The evening plan
  had sized to the rainy/cloudy `45%` morning target (`48%` with headroom) while
  the morning forecast moved to sunny/normal `35%`; it arrived on the higher
  target, so the flip cost charge but did not expose a threshold miss. Reopen
  conditions remain unfired; one qualifying post-deploy morning remains.
- Not counted, 2026-12-04 (`07:00` flipped to `rainy/cloudy` `45%` after
  `normal` `35%` at `06:00`–`06:40`, like 2026-12-01): overnight the Thursday
  `18:00` plan started from `76%` with a completion target clamped to `100%`
  (`228 min`, `1776 W` hourly-profile weekday load, sunrise target `45`). It
  closed `topup-target-reached` at `21:12` after `192 min` (`2252 W` implied vs
  `1950 W` planned). It also rode through an unscheduled `18:51`–`19:06`
  outage at `82%`. Post-window sampled discharge averaged `1753 W` (`-1.3%` vs
  the estimate); SOC fell `98%` (`21:22`) to `45%` by `06:39` (sunrise
  about `06:42`), three points under the `48%` headroom target because the
  window was clamped at full, so no estimate lever applies. The `06:00`, `06:30`
  and `06:40` rows (`49%`, `46%`, `45%`; projected `39%`, `38%`, `37%`) were
  `no-change` against `normal` `35%`. `07:00` read `43%` under the
  `rainy/cloudy` `45%` threshold. It clamped a `3221 W` spike to the
  `1373 W` hourly median (N26) and held one Utility top-up from `07:00` to
  `07:42` (`43% -> 48%`, two mode writes), so N29 held to one hold. PV crossed
  load between `07:39` (`268 W` vs `1968 W`) and `08:09` (`1011 W` vs
  `710 W`). The scheduled cut came late, at `09:24`–`09:39`, with SOC at `48%`
  before and `47%` at the first off reading. The `11:05`–`13:05` pre-cut rows
  for the afternoon window deferred cleanly (`deferred-to-later-preserve`).
  This is the second morning where the `07:00` forecast flipped to
  `rainy/cloudy` and cost a hold. With `35%` the hold would not have run: the
  no-hold projection at the cut was `38%`. The count stays at 2 of 3. Under
  N34 the remaining qualifying morning is picked up by the watch trigger
  instead of a daily read.
- Post-deploy watch read 3 of 3, 2026-12-05 (part-cloud `normal` `35%`):
  overnight, the `18:00` plan (`44%` start, `365 min` to unclamped `83.54%` on
  `1789 W` weekday hourly median, `1950 W` planned rate, sizing to `48%` from
  `45%` rainy/cloudy) closed `topup-target-reached` at `00:04` (`364 min`,
  `84%`, `1978 W` implied rate) and drained at `~1674 W` SOC-implied (`1722 W`
  sampled mean load, `1851 W` mean discharge) to `~47%` at sunrise `06:42`
  (`-1` point vs target). All four pre-cut preserve rows (`06:00` `51%`,
  `06:30` `49%`, `06:40` `48%`, `07:00` `46%`) read `normal` `35%` and were
  `no-change` (projected `39–42%`), so `0` morning holds ran. Two brief cuts
  occurred (`07:31–07:46` at `43% -> 42%`, scheduled `08:01–08:16` at
  `41% -> 40%`, `+5` points above `35%`). Morning sun was slow (PV stayed below
  load until `10:31` at `1427 W` vs `1382 W`, charging by `10:46` at `2005 W`
  vs `1694 W`), draining to a `32%` trough before `11:05` preserve (`normal`
  `35%`) ran a `32 min` hold (`32% -> 38%`) ahead of the afternoon window.
  `morning-watch` replay is clean. With `2026-12-02` (`39%`/`40%`),
  `2026-12-03` (`44%`), and `2026-12-05` (`41%`/`40%`) all clean, N30's
  three-morning post-deploy watch is satisfied and closed.
- Weekly drift check, 2026-12-06 and 2026-12-07 (both `rainy/cloudy` `45%`,
  clean):
  - `2026-12-06`: `18:00` plan (`45%` start, `330 min` to unclamped `80.69%` on
    `1775 W` weekend hourly median, sizing to `38%` from `35%`) closed
    `topup-target-reached` at `23:30` (`330 min`, `81%`, `1964 W` implied),
    drained at `~1581 W` SOC-implied (`1565 W` mean load, `1680 W` mean
    discharge) to `~44%` (`+6` over `38%`, inside the variance floor;
    counterfactual `~76.5%` end SOC / ~`40 min`). Morning flipped to
    `rainy/cloudy` `45%`: `06:00` (`46%`) deferred cleanly; `06:30` (`44%`) ran
    one bounded hold (`35 min`, `44% -> 48%`, ending `07:05` past `07:00`, so
    N29 held to 1 hold); `08:00` started `44%` with no observed cut and PV
    crossing load between `08:21` and `08:36`.
  - `2026-12-07`: `18:00` plan (`82%` start, `193 min` to clamped `100%` on
    `1733 W` weekend hourly median, sizing to `48%` from `45%`) closed
    `topup-target-reached` at `20:40` (`160 min`, `100%`, `2025 W` implied) and
    drained on a quiet Sunday night at `~1320 W` SOC-implied (`1242 W` mean
    load, `1325 W` mean discharge) to `56%` at `06:40` (`+8` over `48%`;
    clamped quiet-night outlier, no estimate lever). All four pre-cut rows
    (`58%`–`54%`, `rainy/cloudy` `45%`) were `no-change` with `0` holds —
    `07:00` cleanly clamped a `2576 W` spike (`1.6x` 80th percentile `1637 W`)
    to the `1472 W` hourly median (N26). `08:00` started `52%`–`53%` with no
    observed cut and PV crossing load by `07:40` (`776 W` vs `759 W`).
  - No systematic drift in the 14-day hourly profile (`21.6 kWh` / `1802 W`
    weekday+weekend avg; weekday `22.1 kWh`, weekend `19.2 kWh` vs `22.5 kWh`
    bands) or evening charge rate (`1964–2025 W` actual vs `1950 W` planned);
    no mode-timing change proposed.
- Rescoped, 2026-11-26, after N31: the trace-rain fix already moves the clear
  mornings to the sunny `35%`, so N30 now covers only the part-cloud mornings
  that stay `normal` (cloud `36–69%`). The forecasts at the last pre-cut job
  (`07:00`): 11-17 `34%`/`0.4 mm`, 11-19 `41%`/`0.7`, 11-20 `37%`/`0.5`,
  11-21 `30%`/`0.2`, 11-22 `32%`/`0.3`, 11-23 `100%`/`1.3`, 11-24 `47%`/`0.3`,
  11-25 `45%`/`0.5`, 11-26 `18%`/`0.1`. Under the strict rule none was sunny;
  under N31, 11-17, 21, 22 and 26 are. The ones left are 11-19, 20, 24 and 25,
  and all four were PV-positive by about 08:00. N30's evidence should now
  count only part-cloud mornings, and on those the step-1 record should add
  the max cloud at `07:00` and the PV-crossover time.
- Not taken, 2026-11-26: sizing the N20 pre-cut hold's drain headroom to the
  time left after the hold instead of the full hour to the cut. On 11-26 it
  over-charged by about 3-4 points (target `44.66`, about `41` needed), but
  under N31 that morning has no hold at all, and the saving elsewhere is about
  `0.5 kWh` on the rarer mornings that still hold. Reopen if two post-N31
  mornings hold and the cut starts four or more points above the threshold.
- Done when: either `DRY_SEASON_THRESHOLDS["normal"]` is lowered to `35%` and
  verified over three post-deploy mornings, or the owner decides to keep `40%`
  and records the verdict in `Settled Decisions`.

### N5. Confirm the preserve-window deferral in production

- Status: shipped 2026-11-10 (PR #54), moved to `Standing Watches` on
  2026-12-01 (unit-tested defensive edge-case guard; waiting for a natural
  occurrence). Read-only.
- Why: PR #54 keeps the Utility hold when a time-boxed top-up ends inside a
  preserve window with SOC under the threshold. No such top-up has ended in
  production since it deployed on 2026-11-10.
- Done when: an audit row with action `topup-complete-deferred` is seen and the
  following scheduled `return-sbu` returned to SBU as planned.
- Read, 2026-11-20: still no `topup-complete-deferred` row. The latest
  completions (11-19 06:01-07:07 at 43-45%, 11-20 00:59 at 86%) ended outside
  a preserve window or above its threshold; the 11-19 21:17 hold expired
  instead of completing.
- Read, 2026-11-21: still no `topup-complete-deferred` row. The 11-20 18:00
  window ran 140 planned minutes from 86%, closed `topup-expired` at 99% at
  20:21 on a 1661 W implied rate against 1879.6 planned (taper at the top),
  and the 20:21:07 `return-sbu` switched to SBU outside any preserve window.
- Read, 2026-11-22: still no `topup-complete-deferred` row. The 11-21 18:00
  window closed `topup-target-reached` at 22:02 at 100%, far outside any
  preserve window, and its `return-sbu` switched to SBU as planned.
- Read, 2026-11-23: still no `topup-complete-deferred` row. The night's last
  pre-cut hold (07:00, on the 87% overnight arrival) closed `topup-expired` at
  07:55 at 56% against a 60.33% target — above the 45% rainy/cloudy threshold —
  so the deferral condition never applied. The 07:55:03 `return-sbu` was
  `lock-skip`ped against the completion check and the 07:55:10 one switched to
  SBU as planned.
- Read, 2026-11-24: still no `topup-complete-deferred` row, and this morning is
  the closest the condition has come. The 06:30 job switched with the live SOC
  at 36% already under the 40% threshold, so the hold took the bare threshold
  as its target (`soc >= threshold` is the branch that adds the headroom),
  completed `topup-target-reached` at 40% at 07:06 inside the preserve window,
  and `_defer_completion_to_scheduled_return` returned SBU because 40 >= 40.
  The 54 minutes on battery to the cut took the 08:00 start to 38%. Deferring
  to the 07:55 return-sbu instead would hold Utility about 49 minutes for
  roughly 1.1 kWh of grid to keep 0.6 kWh (2 points), and PV was 2000 W against
  1003 W of load two minutes into the cut, so the two points cost nothing. The
  guard stays as shipped.
- Read, 2026-11-25: still no `topup-complete-deferred` row. Both pre-cut holds
  (`06:40` and `07:00`) started with live SOC at 39% under the 40% threshold,
  took the bare 40% target, completed `topup-target-reached` at 40% (`06:51`
  after 11 min, `07:06` after 6 min), and returned SBU because `40 >= 40`. The
  repeat short-cycling between those two jobs is tracked as N29.
- Read, 2026-11-26: still no `topup-complete-deferred` row. The only pre-cut
  hold (`07:00`, live `41%`, target `44.66%`) closed `topup-target-reached` at
  `07:32` at `45%`, inside the preserve window but above its `40%` threshold,
  so the deferral condition never applied; the `07:32:09` `return-sbu`
  switched to SBU and the `07:55` one found SBU already.
- Read, 2026-11-27: still no `topup-complete-deferred` row. Zero morning holds
  ran (`06:00`, `06:40`, and `07:00` cleared at `35%` sunny; `06:30` deferred),
  and last night's `18:00` top-up closed `topup-target-reached` at `23:43` at
  `83%`, outside any preserve window.
- Read, 2026-11-28: still no `topup-complete-deferred` row. Zero morning holds
  ran (`06:00`–`07:00` all cleared at `65–68%` against `45%` rainy/cloudy), and
  last night's `18:00` top-up closed `topup-target-reached` at `21:22` at `99%`,
  outside any preserve window.
- Read, 2026-11-29 (early `06:44` pre-cut read, completed 2026-11-30): still no
  `topup-complete-deferred` row. Last night's `18:00` top-up closed
  `topup-expired` at `20:43` at `99%`, outside any preserve window, and its
  `return-sbu` switched to SBU at `20:43:06`. The `06:00`–`06:40` preserve jobs
  deferred cleanly to `07:00`, which switched from `48%` and closed
  `topup-target-reached` at `07:32` at `51%` (above the `45%` rainy/cloudy
  threshold) and returned SBU at `07:32:10`.
- Read, 2026-11-30: still no `topup-complete-deferred` row. Last night's `18:00`
  top-up closed `topup-target-reached` at `23:17` at `92%`, outside any preserve
  window. Both morning holds (`06:00`–`06:52` `42% -> 48%`, and `07:00`–`07:27`
  `47% -> 50%`) completed above the `45%` rainy/cloudy threshold and returned SBU
  as planned.
- Read, 2026-12-01: still no `topup-complete-deferred` row. Last night's `18:00`
  top-up closed `topup-target-reached` at `22:10` at `97%`, outside any preserve
  window. The `06:00`–`06:40` preserve jobs deferred cleanly to `07:00`, which
  switched from `41%` (under the `45%` rainy/cloudy threshold, target `48.0%`)
  and held until `07:55`; the `07:55:02` `topup-complete-check` was
  `lock-skip`ped against `return-sbu` (and live SOC was `47% >= 45%`, so
  deferral would not have applied anyway), and `return-sbu` switched to SBU at
  `07:55:05` at `47%`.
- Read, 2026-12-02: still no `topup-complete-deferred` row. Last night's `18:00`
  top-up closed `topup-target-reached` at `20:57` at `96%`, outside any preserve
  window. The `06:00`–`06:40` preserve jobs deferred cleanly to `07:00`, which
  switched from `34%` (under the `35%` normal threshold, target `38%`) and
  closed `topup-target-reached` at `07:37` at `38% >= 35%`, returning SBU at
  `07:37:07`.
- Read, 2026-12-03: still no `topup-complete-deferred` row. Last night's `18:00`
  top-up closed `topup-target-reached` at `00:06` at `83%`, outside any preserve
  window. All four pre-cut rows were `no-change` above `35%` (`52%`, `49%`,
  `48%`, `46%`; projected cut SOC `42%`, `41%`, `42%`, `41%`), so no morning
  hold ran. `return-sbu` found SBU already active at `07:55` and `watchdog-sbu`
  verified it at `08:01`. Watch stays standing for a `06:30`/`06:40`
  under-threshold morning.

### N24. The pre-cut projection basis: read all three, keep the sample

- Status: answered 2026-11-22, watch standing. No basis change is justified on
  the evidence below, so nothing here moves mode timing; reopen only if a
  second false hold or any missed hold appears — which is what N26 owns.
- Why it was opened: `projected_soc_at_outage_start` drains linearly from the
  single `outPutPower` reading and the minutes to the cut. On 2026-11-21 the
  same formula produced 36.35% at 06:00 (48% live, implying about 1747 W over
  the 120 minutes) and 41% at 06:30 (46% live, 945 W), so the 06:00 job
  deferred and the rest cleared. That looked like one noisy input deciding the
  morning.
- Measurement, 2026-11-21: every pre-cut job row on the four cut mornings with
  readings, re-run under three bases — the recorded `load_w` sample, the
  current hourly-profile medians (1515 W at 06:00, 1392 W at 07:00), and the
  net `discharge_w` (which already carries the PV offset) — against the SOC at
  the first cut reading. Last pre-cut job of each morning:

  | Morning | Threshold | Live | Sample | Profile | Discharge | Arrival |
  |---|---|---|---|---|---|---|
  | 2026-11-18 (06:30, last job that ran) | 45 | 42 | 34.0 | 34.8 | 31.7 | 41 |
  | 2026-11-19 (07:00) | 40 | 42 | 39.0 | 37.4 | 39.6 | 44 |
  | 2026-11-20 (07:00) | 40 | 56 | 52.0 | 51.4 | 51.9 | 55 |
  | 2026-11-21 (07:00) | 40 | 45 | 41.0 | 40.4 | 41.9 | 44 |
  | 2026-11-22 (07:00) | 40 | 44 | 38.1 | 39.4 | 38.3 | 44 |

- What it says: the three bases never diverge by more than 3.5 points and the
  mean bias at the last job is 4.5 points pessimistic for the sample, 5.0 for
  the profile and 4.7 for net discharge — within a point of each other on four
  mornings. The profile, which the task proposed, is the *worst* of the three,
  and the shipped sample basis is not the weakest. All three lose to the PV
  that rises between the last job and the cut — on 2026-11-20 from 171 W at
  06:58 to 2639 W at 08:01 against a 1.3 kW house — which no instantaneous
  input can see. The lever that fixes that is the deferral, not the input, and
  it is already shipped (N20).
- The one false hold on record predates it: 2026-11-19 07:00 projected 39.0%
  against a 40% threshold with a 152 W PV reading and switched, for a cut that
  started at 44%. That is about 1 kWh of grid on a morning where four jobs
  switched; the deferral would have sent the 06:00, 06:30 and 06:40 jobs to the
  07:00 re-decision, but the 07:00 sample was pessimistic on its own.
- Watch read, 2026-11-22: the 07:00 job projected 38.1% against a 40%
  threshold and switched, and the cut started at 43-44%, which is the surface
  shape of a second false hold. It is not one: the hold's own 16-minute charge
  supplied 2 of those points, and the no-hold counterfactual — 44% draining
  about 1.2 points in the 16 minutes the charge masked, then the measured 4
  points/h to the cut — arrives at about 40%, on the threshold. The sample was
  about 2 points pessimistic against that basis, better than the 4.5-point mean
  above, so the watch condition (second false hold, or an arrival below the
  threshold after the last job) did not fire and the basis stays as shipped.
  The fifth row's `Arrival` column carries the hold's 2 points, like the 11-19
  row; the counterfactual, not that column, is the error measure.
- Watch fired, 2026-11-23: the 07:00 job, the last before the cut, held on a
  4611 W sample — 2.7 times the 07:00 hour's 80th percentile — and the cut
  started at 56%. The three bases diverge by ten points on that morning rather
  than one, so the input question is open again; it is now N26. The table above
  still answers the PV-positive case with a plausible sample.
- Watch read, 2026-11-24: neither watch condition fired — no second false hold
  and no arrival below the threshold after a last job that cleared — so the
  basis stays. The 06:30 job, the last that decided, sampled 1958 W against the
  06:00 hour's 80th percentile of 1835 W and projected 26.1% at the 08:00 cut
  from a live 36%: 1958 W for the 90 minutes to the cut is 9.8 points, so the
  projection matched the no-hold arithmetic and the hold it started is what put
  the cut at 38% (N5 read). The profile basis (1545 W at
  06:00 → 28.3%) and net discharge (about 2000 W → 26.0%) also cleared the
  threshold, so all three agreed in the switch direction — the first such
  morning after the four where the three bases agreed in the clear direction.
- Watch read, 2026-11-25: neither watch condition fired — no false hold (both
  `06:40` and `07:00` read live `39%`, already under the `40%` threshold) and no
  under-threshold arrival after a last job that cleared. At `07:00` (the last
  pre-cut job), the live sample (`1641 W`) projected `34%` at `08:00` from `39%`
  against a ~`37%` no-hold counterfactual (actual `38%` after the 6-minute `+1%`
  hold, with PV crossing over at `07:55` at `1597 W` against `1646 W` load) —
  3.0 points pessimistic, inside the 4.5-point historical mean; the `07:00`
  hourly profile median (`1400 W` → `34.3%`) agreed within a point.
- Steps: none now. If a second false hold appears at a last pre-cut job, or any
  morning arrives below the threshold after its last job cleared it, read that
  morning against this table before proposing anything — and prefer widening
  the deferral to the cut hour over re-basing the input.
- Done when: closed as answered; the watch condition fired on 2026-11-23 and
  the input question continues as N26.

### N26. Keep one transient load sample from deciding the pre-cut hold

- Status: shipped 2026-11-23 (PR #138), **watch satisfied and closed 2026-11-27**.
  Option 3 was chosen and merged at the owner's direction; both clauses of the
  done condition are now met.
- Why: the pre-cut projection drains a single `outPutPower` reading to the
  scheduled cut. On 2026-11-23 the 06:40 job projected 45.0% at the 08:00 cut
  from a 1508 W sample and cleared; twenty minutes later the 07:00 job, the
  last before the cut, projected 34.6% from a 4611 W sample and switched, with
  a hold target of 60.33% — the 45% threshold plus the 15.3-point projected
  drain. The hold closed `topup-expired` at 07:55 at 56%: 55 minutes, six
  points, about 2.0 kWh of grid. Sustained load around both jobs was
  1487-1519 W (the hour's median is 1328 W, its 20-80 band 1060-1697 W), so
  4611 W was a transient. The no-hold counterfactual is 50% draining about
  1500 W for the hour to the 08:00 cut, i.e. 45.0% — on the threshold, which is
  the arrival the hold exists to produce. The cut started at 56% instead.
- Why the N24 table did not cover it: those four mornings had all three bases
  pessimistic for one shared reason — PV rising between the last job and the
  cut, invisible to every instantaneous input. A spike is a different failure:
  one sample wrong by 3x, not a bias in a mean. On this morning the profile
  (1328 W to 45.6%), net discharge (1495 W to 45.0%) and the 06:40
  sample (1508 W to 45.0%) all cleared; only the 07:00 sample held.
- Cost: the first false hold (2026-11-19, 39.0% projected against 40) spent
  about 1 kWh; this one spent about 2.0 kWh and bought 11 points of cut-start
  margin the threshold did not need.
- Options, one input per PR, owner picks:
  1. Clamp the sample to the job hour's 20-80 percentile band before
     projecting. Bounded and keeps the shipped basis elsewhere, but silently
     caps a genuinely high-load hour.
  2. Project from the median of the last three 15-minute dashboard samples
     instead of one reading. Filters spikes, and the PV blindness that the
     4.5-point mean bias comes from stays as it is.
  3. Fall back to the hourly-profile median only when the sample exceeds the
     hour's 80th percentile by more than 50%. Narrowest: it fires only on the
     shape that misfired.
- Decision, 2026-11-23: option 3, the narrowest and the only one-sided one.
  `pre_cut_load_basis` replaces the reading with the current hour's profile
  median only when the sample exceeds 1.5 times that hour's 80th percentile
  (2546 W at 07:00); every other case — a quiet reading, an hour without three
  days, a missing band, a reading inside the ratio, or any read failure —
  keeps today's behaviour exactly. It adds no call and no new failure mode to
  the decision: the rows are the local snapshot file the top-up planner already
  reads, and the substitution is written into the audit note beside the
  projection. Against this morning it projects 45.6% at 07:00 instead of 34.6,
  clears, and the cut starts at about 45 rather than 56.
  Option 1 was rejected as broader without being sufficient: clamping at the
  80th percentile still projects 44.3% at 07:00, so it would have held today
  anyway while also touching every ordinary high-load morning. Option 2 was
  rejected as two-sided and coupled: a median of three readings filters a
  genuinely rising load back towards older, lighter samples, and it makes a
  mode decision depend on the dashboard refresh cadence, so a stale snapshot
  file would project from hours-old readings.
- Shipped and verified on deploy, 2026-11-23: replaying the same 07:00 decision
  against the production snapshot history reads 1368 W and 45.4% at the cut for
  the 4611 W sample (2.8x that hour's 80th percentile of 1648 W), while 1508 W
  and 1600 W pass through untouched at 45.0% and 44.7%. The cut that morning
  would have started near 45% instead of 56%, without the 55-minute hold.
- The shape is not new to the repo: `_planning_load_w` already refuses to let a
  live reading raise a night plan above the learned load, so the pre-cut
  projection was the one consumer of a raw `outPutPower` reading left
  unbounded. Option 3 follows that precedent — fall back to the learned hour
  median — rather than inventing a clamp the night plan does not use.
- Watch: the next two cut mornings, one quiet and one PV-positive. The two
  tests added with the option cover the shape: a 4611 W reading leaves SBU and
  audits the substitution, a 1600 W reading still switches. The audit note
  names the median, the sample and the ratio whenever it fires, so the read
  needs no extra data.
- Watch read, 2026-11-24: first of the two cut mornings, and the clamp was not
  exercised. The 06:30 job, the only one before the cut that decided (06:40 was
  `lock-skip`ped, and the 07:00 one found Utility already), sampled 1958 W
  against the 06:00 hour's 80th percentile of 1835 W — ratio 1.07 against the
  1.5 threshold — so `pre_cut_load_basis` kept the reading and the audit note
  carries no substitution. It switched once and its 36-minute hold completed
  `topup-target-reached` at 40%, 4 points above the 36% it started from.
- Watch read, 2026-11-25: second cut morning since deploy, and the 1.5x clamp
  was again not exercised (`06:40` sampled `1824 W` against the 06:00 hour's
  80th percentile `1835 W`, ratio `0.99`; `07:00` sampled `1641 W` against the
  07:00 hour's 80th percentile `1722 W`, ratio `0.95` — no substitution in
  either audit note). The `07:00` last pre-cut job projected `34%` at `08:00`
  against a ~`37%` no-hold counterfactual (3.0 points pessimistic; actual `38%`
  at `08:00` after the 6-minute hold, while the estate cut itself started late
  between `09:10–09:25` at `46–47%` SOC under `3.5–4.4 kW` PV; yesterday's
  `15:00–18:00` supply stayed on all window). Because both post-deploy mornings
  started below the `40%` threshold, the second clause of the done condition
  ("a morning whose no-hold path starts at or above the threshold sees no hold
  at all") has not been observed yet; watch stays standing.
- Watch read, 2026-11-26: the clamp fired for the first time in production. The
  `07:00` job (last pre-cut, live `41%`) read `3316 W`, 1.9x the 07:00 hour's
  80th percentile `1722 W`, and `pre_cut_load_basis` substituted the `1400 W`
  median, as the audit note records. It still projected `36%` at the cut and
  switched, so the clamp did not change the decision. The spike was real but
  short: the `06:56` snapshot read `3316 W` and the `07:11` one `1695 W`, and it
  had already cost about two points between `06:41` (44%) and `07:00` (41%).
  No-hold counterfactual from the snapshots: `41%` at `07:00`, net drain
  load minus PV of about `1.4`, `1.2`, `0.4` and `0` kW over the four quarter
  hours to `08:00` (PV `314` → `673` → `1437` → `1887 W`), about `0.73 kWh` or
  2.4 points, so about `38.6%` at the cut — under the threshold, so the hold was
  justified and the `36%` projection was 2.6 points pessimistic, the second
  morning inside three points (`3.0` on 11-25). The hold took `41%` to `45%` in
  32 minutes. Clause 1 of the done condition is met; clause 2 (no hold when the
  no-hold path clears the threshold) is still unobserved, so the watch stays.
- Watch read, 2026-11-27 (watch satisfied): the `1.5x` clamp was not exercised
  (`06:30` sampled `2173 W` against `1835 W` 80th percentile, ratio `1.18`,
  deferred by N20; `07:00` last pre-cut job sampled `770 W` against `1614 W`,
  ratio `0.48`). `07:00` projected `41%` against `40%` actual cut start (`1.0`
  point error — third consecutive cut morning inside three points after `3.0` on
  11-25 and `2.6` on 11-26), and the morning's no-hold path cleared the `35%`
  sunny threshold (and even `40%` normal) with zero holds. Both clauses of the
  done condition are now met; watch closed.
- Done when: two cut mornings show the last pre-cut job's projection within
  three points of the arrival, and a morning whose no-hold path starts at or
  above the threshold sees no hold at all.

### N28. Evaluate tomorrow morning's weather window in `next_morning_preserve_target_soc`

- Status: shipped 2026-11-25 at the owner's direction, **watch satisfied and
  closed 2026-11-30**.
- Why: `next_morning_preserve_target_soc` (`growatt_guard/topup.py`) called
  `choose_preserve_threshold(config, today=morning.date())`, which forwarded
  `today` only to `current_season` and ran `analyze_weather_window` against
  `dt.datetime.now()` (18:00–22:00 evening sky at the 4-hour default) instead
  of tomorrow morning's preserve window. Five evening plans quoted
  `morning_target_soc=35` ahead of a normal `40%` morning (2026-11-19 through
  11-22 and 2026-11-24), and 2026-11-23 evening quoted `45%` ahead of a normal
  `40%` morning. On 2026-11-24 18:00 the plan was not clamp-bound (`155 min`,
  `80%` to `96.72%`, `1753 W` planned vs `1728 W` SOC-implied, `1950 W` vs
  `1962 W` implied rate) and hit its `38%` target (`39–40%` at sunrise), landing
  one point under the morning's `40%` threshold and forcing two morning holds;
  sizing to `40` (`43%` target) asks `179 min` (`99.38%` end SOC) and arrives
  at `43.8%` with zero morning holds.
- Shipped: `analyze_weather_window` and `choose_preserve_threshold` accept an
  optional `window_start: dt.datetime | None = None` (normalized to
  `weather_timezone` and failing closed to `unavailable` if the forecast omits
  that window), and `next_morning_preserve_target_soc` passes
  `window_start=morning`. Live morning callers keep `window_start=None`.
- Done when: three post-deploy evening `auto-topup-check` plans quote a
  `morning_target_soc` matching the following morning's weather category
  (outside genuine overnight forecast shifts).
- Watch read 1 of 3, 2026-11-26: the 2026-11-25 18:00 plan quoted
  `morning_target_soc=40`, and every preserve row from `06:00` to `07:00` used
  `normal` at `40%`, so it matched. The midday category has flipped again (the
  `08:10` health check reads sunny, max cloud 11%, dry-season `35%`), which is
  the 2026-11-20 shape; read the morning's category from its audit rows, not a
  later dashboard.
- Watch read, 2026-11-27 (overnight boundary shift; still 1 of 3 clean matches):
  the `2026-11-26 18:00` plan (running post-N31, deployed `08:32`) quoted
  `morning_target_soc=40` (`normal`), while `06:00`–`07:00` preserve rows read
  `sunny` (`35%`, max cloud `31–34%`, rain `0.1–0.2 mm`) and `08:28` flipped
  back to `normal` (`40%`, max cloud `60%`, rain `0.3 mm`). Because N31 was
  already live at `18:00`, this was a genuine overnight forecast shift right on
  the `35%` cloud boundary rather than a window-start mismatch; wait for two
  more clean matching evenings.
- Watch read, 2026-11-28 (second consecutive overnight forecast shift; still 1
  of 3 clean matches): the `2026-11-27 18:00` plan quoted
  `morning_target_soc=40` (`normal`), while `06:00`–`07:00` preserve rows read
  `rainy/cloudy` (`45%`, max cloud `91%`, rain `0.4–1.0 mm`, rising to `1.5 mm`
  at `08:50`). Wait for two more clean matching evenings.
- Watch read 2 of 3, 2026-11-29 (clean match): the `2026-11-28 18:00` plan
  quoted `morning_target_soc=45` (`rainy/cloudy`), and all morning preserve rows
  (`06:00`–`07:00`) plus the `06:44` health check read `rainy/cloudy` (`45%`,
  max cloud `93%`, rain `0.3 mm`).
- Watch read 3 of 3, 2026-11-30 (watch satisfied): the `2026-11-29 18:00` plan
  quoted `morning_target_soc=45` (`rainy/cloudy`), and all four morning
  preserve rows (`06:00`–`07:00`, max cloud `84%`, rain `1.3–1.4 mm`) plus the
  `09:30` health check (`49%`, `1.1 mm`) read `rainy/cloudy` (`45%`). Three
  clean matches (`11-26`, `11-29`, `11-30`); watch closed.

### N29. Stop repeat morning short-cycling when live SOC enters a preserve job under the threshold

- Status: shipped 2026-11-25 at the owner's direction, watch standing for the
  next cut morning that enters a preserve job under its threshold.
- Why: on 2026-11-25 (normal, `40%` threshold), `06:40` read live `39%`,
  switched to Utility targeting bare `40%`, completed at `06:51` (`11 min`) and
  returned SBU; nine minutes later `07:00` read `39%` again, switched to Utility
  a second time targeting bare `40%`, completed at `07:06` (`6 min`) and
  returned SBU again — four mode writes in 26 minutes for `+1%` twice, still
  draining to `38%` by `07:55`/`08:01`.
- Choice (Option 2 over Option 1): `_record_preserve_utility_hold`
  (`growatt_guard/modes.py`) now always adds `auto_topup_headroom_soc` (`+3`
  points -> `43%` on a `40%` threshold) even when `soc < threshold`, while
  keeping `drain_soc` gated on `soc >= threshold` (N20's deferred last-job
  branch). Simulating both options on the `2026-11-24` (`06:30`, `36%`,
  `drain=9.8%`) and `2026-11-25` (`06:40`, `39%`, `drain=8.1%`) mornings showed
  Option 1 (`threshold + drain_soc`) would hold Utility all the way to `07:55`
  and over-charge to `48–50%`, whereas Option 2 (`43%`) finishes around `07:13`
  to `07:33` (past the `07:00` job, one hold / two mode writes) and arrives at
  `~41–42%` at `08:00`.
- Done when: a morning entering a preserve job under the threshold runs at most
  one Utility hold before the cut (two mode writes, not four) and arrives at or
  above the threshold at the scheduled cut time.
- Watch read, 2026-11-26: not exercised. Every pre-cut job read live SOC at or
  above `40%` (48, 45, 44, 41), so the `07:00` hold took the N20 branch with
  `max(3, drain 4.66)` as headroom (target `44.66%`). It was still one hold and
  two mode writes, arriving at `45%`.
- Watch read, 2026-11-27: not exercised. Every pre-cut job read live SOC well
  above `35%` (`48`, `45`, `45`, `44`) and zero holds ran.
- Watch read, 2026-11-28: not exercised. Every pre-cut job read live SOC well
  above `45%` (`68`, `66`, `66`, `65`) and zero holds ran.
- Watch read, 2026-11-29 (completed 2026-11-30): not exercised (`06:00`–`07:00`
  all entered with live SOC `>= 45%`: `54%`, `51%`, `50%`, `48%`; `07:00` ran
  one N20 hold `48% -> 51%`).
- Watch fired, 2026-11-30: first live under-threshold exercise (`06:00` entered
  at `42% < 45%`), and it ran **two** Utility holds / four mode writes:
  `06:00`–`06:52` (`42% -> 48%` on N29's `+3%` headroom) finished eight minutes
  before `07:00`, then `07:00` (`47% >= 45%`, N26 clamping a `3350 W` spike to
  the `1400 W` median) projected `42% < 45%` and ran a second hold
  `07:00`–`07:27` (`47% -> 50%`), arriving at `50%` at `08:00`. Follow-up
  evaluated and closed as N33 in `Settled Decisions` (leave N29 as shipped;
  reopen if a second `06:00` under-threshold double-hold occurs). Watch stays
  standing for a `06:30`/`06:40` under-threshold morning.
- Watch read, 2026-12-01: exercised at `07:00` (`06:00`–`06:40` read `normal`
  `40%` and deferred; `07:00` flipped to `rainy/cloudy` `45%` with live
  `41% < 45%`), took N29's `+3%` headroom (`target SOC 48.0%`), ran **one**
  Utility hold (`07:00`–`07:55`, `41% -> 47%`, two mode writes), and arrived at
  `48%` at the `08:00` cut. Watch stays standing for a `06:30`/`06:40`
  under-threshold morning.
- Watch read, 2026-12-02 (early `07:49` pre-cut read): exercised at `07:00`
  (`06:00`–`06:40` deferred above `35%` at `40%`, `37%`, `36%`; `07:00` entered
  at live `34% < 35%`), took N29's `+3%` headroom (`target SOC 38%`), and ran
  **one** Utility hold (`07:00`–`07:37`, `34% -> 38%`, two mode writes; `39%` at
  `07:49`). `08:00` cut-start arrival pending; watch stays standing for a
  `06:30`/`06:40` under-threshold morning. Completed on 2026-12-03: scheduled
  `08:00` arrival was `39%`, four points above `35%`, with no repeat hold.

### N31. Count trace forecast rain under a clear sky as sunny

- Status: shipped 2026-11-26 at the owner's direction, watch standing for the
  next three clear mornings with trace rain in the forecast.
- Why: `analyze_weather_window` called a window sunny only on `total_rain == 0`.
  On 2026-11-26 the 06:00-10:00 forecast was 5-27% cloud with `0.1 mm` at 06:00
  and 08:00, so 0.2 mm made it `normal` (`40%`) instead of sunny (dry-season
  `35%`). By 08:10 the window had moved past the rain hours and read sunny. At
  `35%` the `07:00` job's `36%` projection clears: no hold (about `2 kWh` of
  grid), and the cut starts near the `38.6%` no-hold counterfactual instead of
  `45%`.
- Shipped: `WEATHER_SUNNY_MAX_RAIN_MM` (default `0.5`) is the total forecast
  rain over the lookahead that still counts as sunny. The cloud limit
  (`WEATHER_SUNNY_THRESHOLD`) and the rainy/cloudy branch (`1 mm` or `70%`) are
  unchanged, and `0` restores the strict rule. Because the evening plan reads
  the same function for tomorrow's window (N28), trace-rain clear mornings now
  also plan to the sunny target (`35 + 3`) rather than `40 + 3`.
- Done when: three cut mornings whose forecast carried `0 < rain <= 0.5 mm` under
  the sunny cloud limit used the sunny threshold in their preserve rows and
  started the cut at or above it, or one such morning starts the cut below the
  sunny threshold with PV below load. That second case reopens this and N30.
- Watch read 1 of 3, 2026-11-27: first live fire. All four pre-cut jobs
  (`06:00`–`07:00`) carried trace rain under the `35%` cloud limit (`max cloud
  34%, rain 0.1 mm` at `06:00`–`06:40`; `31%, 0.2 mm` at `07:00`), used the
  `35%` sunny threshold, ran zero holds (`06:30` deferred cleanly on a `2173 W`
  reading), and started the `08:00` cut at `40%` (`5` points above `35%`).
  Clouds thickened after the cut (`08:28` read `normal`, `60%` max cloud,
  `0.3 mm`), holding PV at `534–651 W` below `731–1095 W` load through `08:28`
  (`39%` SOC), still four points above `35%`, so the reopen condition did not
  fire.
- Watch read, 2026-11-29 & 2026-11-30: not exercised (`rainy/cloudy` `45%` on
  both mornings; still 1 of 3).
- Watch read, 2026-12-01: not exercised (`normal` `43%` max cloud at
  `06:00`–`06:40`, `rainy/cloudy` `98%` at `07:00`; still 1 of 3).
- Watch read, 2026-12-02: not exercised (`normal` `44%` max cloud at
  `06:00`–`07:00`, above the `35%` sunny cloud limit; still 1 of 3).
- Watch read, 2026-12-03: not exercised. The `06:00`–`06:40` rows used sunny
  `35%`, but `07:00` was `normal` `35%` rather than a qualifying clear/trace-rain
  morning; still 1 of 3.

### N32. Read 14 days of snapshot history for the hourly load profile so Saturdays qualify

- Status: shipped 2026-11-27 (PR #152), **watch satisfied and closed
  2026-11-29**.
- Why: `planning_night_load` requires `MIN_PROFILE_DAYS = 3` nights per hour,
  and `weekend` is Saturday–Sunday (2 nights/week). Readers were passing
  `DASHBOARD_METRICS_RETENTION_DAYS = 8` (the dashboard chart's display window)
  even though `DASHBOARD_METRICS_KEEP_DAYS = 90` retains 90 days on disk. In an
  8-day window, Saturday `18:00` can only ever see 2 prior weekend nights, so
  every Saturday night fell back to the band planner (~`2033 W`), while Sunday
  `18:00` barely qualified by catching 3 nights. On live production snapshots on
  2026-11-27, widening to 14 days gives 4 weekend nights (`1816 W` vs ~`2033 W`
  band) while moving weekdays by `+1.2%` (`1787 W` vs `1766 W`, 10 days).
- Shipped: `LOAD_PROFILE_HISTORY_DAYS = 14` in `growatt_guard/load_profile.py`,
  used by `topup.py`, `load_profile.py`, `modes.py`, and `dashboard_service.py`
  / `dashboard_viewmodel.py` (keeping the dashboard's 8-day chart window intact).
- Done when: the next Saturday `18:00` `auto-topup-check` audit row records
  `planned_load_source=hourly profile median (weekend, ...)` instead of falling
  back to the band planner, and `load-profile` shows both weekday and weekend
  hourly totals midweek.
- Pre-test read, 2026-11-28 (release `4e61c92fb3e4` live): `load-profile` now
  shows `14 days` per hour with weekend `18:00` 12h hourly total `21.9 kWh`
  (vs `24.4 kWh` band), and `dashboard.json` `tonight_risk` already quotes
  `hourly profile median (weekend, 12.23h)` (`1832 W`). Tonight's `18:00`
  `auto-topup-check` is the live Saturday acceptance test.
- Watch read, 2026-11-29 (watch satisfied): the Saturday `2026-11-28 18:00`
  `auto-topup-check` audit row recorded
  `planned_load_source=hourly profile median (weekend, 12.67h)` at `1795 W`
  instead of falling back to the band planner (`2008/1887 W`), and
  `load-profile` shows `14 days` per hour with both weekday (`21.2 / 22.5 kWh`)
  and weekend (`21.3 / 23.1 kWh`) hourly totals. Both clauses of the done
  condition are met; watch closed.

## Current Baseline

The following capabilities are implemented and should be preserved:

- Cloud-safe morning and afternoon preservation, verified SBU returns,
  watchdog checks, health reporting, and conditional night auto-topup. A
  projection-triggered preserve defers to the last scheduled job before the
  cut, which sizes its hold to the projected drain so the outage starts at
  the threshold with one acting window per morning. Confirmed live on
  2026-11-22: three deferrals, one 16-minute Utility window, two mode writes,
  and a cut at 43-44% against the 40% threshold. Repeated on 2026-11-23
  (rainy/cloudy, 45% threshold): deferrals at 06:00 and 06:30, a clear at 06:40
  projecting exactly 45.0, then a 55-minute hold started at 07:00 by a 4611 W
  transient sample that took the cut start to 56% (N26). A switch taken on the
  live reading when it is already under the threshold holds to the bare
  threshold instead, so the drain between completion and the cut can take the
  start a point or two below: on 2026-11-24 the 06:30 job switched at 36%,
  completed at 40% at 07:06 and the 08:00 cut started at 38% (N5 read).
- Sunrise planning using a learned hour-of-day night load, falling back to the
  weekday/weekend evening and overnight bands when an hour lacks three days,
  observed charge rates, weather calibration,
  minimum topup duration, SOC safety floors, and a sunrise target raised to
  the next outage morning's preserve threshold.
- Guard-owned Utility holds with restart-safe completion, orphan recovery,
  command locking, deployment safety gates, and audited low-SOC overrides.
- Growatt session reuse, refresh locking, login cooldown handling, API-pressure
  linting, and cloud failure/recovery alerts.
- Confirmed mode writes that re-read inverter state after Utility/SBU changes.
- Discord embeds and a private allowlisted control bot with canonical topup
  status shared across CLI, Discord, dashboard, health, and service diagnostics.
- A mobile-oriented dashboard with live power flow, daily energy, metric source
  paths, freshness, charts, schedule visibility, tonight-risk planning,
  reconciliation, same-time insights, and schema-versioned JSON output. The
  Tonight card projects from a PV-aware sunset SOC whenever the day's
  remaining PV is known, says it is estimating later rather than publishing a
  whole daylight day of load before noon, labels the all-day figure a stress
  estimate, and never sizes a top-up past the battery's headroom (N21, closed
  2026-11-21; the same morning read 9h 44m for 15 kWh on a 44% battery, now
  under two hours from the sunset estimate). The Now tab's alert rows render
  from `dashboard.json` alone and were confirmed against a live one on
  2026-11-22, a `Top-up running` row reading `Owned Utility hold · returning to
  SBU at 46% · ETA 45m` for `automation.utility_hold_detail` (N11, closed
  2026-11-22).
- One observability refresh path that updates the dashboard and PVOutput from a
  shared Growatt read.
- PVOutput live uploads, extended-field fallback, complete weekly-history
  parsing, quota-reserved one-time backfill, and coalesced incident/recovery
  alerts.
- An append-only daily-generation ledger seeded from verified Growatt history
  and advanced from completed late-evening observability days.
- Forecast-versus-actual calibration with evidence thresholds before tuning
  recommendations. The rainy/cloudy factor learns from the last 14 completed
  rainy days and reports the all-history ratio beside it: on 2026-11-12 the
  45-day pooled ratio was 0.83 while the last 11 days pooled 0.70, so the
  long window was hiding a seasonal drop that the 14-day window follows.
- Schedule overrides, outage profiles, dry-plan preview, calendar export, and
  schedule lint for duplicate, fast, or tightly spaced jobs.
- Selective backup/restore with strict validation for active Utility holds and
  durable daily-generation history.
- Read-only service status, deployment preflight, ops review, schedule preview,
  and diagnostic bundle commands with JSON output.
- Atomic packaged production releases with pinned verification, health checks,
  rollback, and wait-for-clear deployment support.
- Public-safe fixtures, probe redaction, secret scanning, public environment
  validation, and repository hygiene checks.
- A backwards-compatible `growatt_power_guard.py` shim, packaged
  `growatt-guard` entry point, split modules, and the `verify_local.sh` gate.
- A read-only top-up outcome scorecard that pairs starts and closures, compares
  planned and actual duration/SOC/load/grid evidence, classifies closure causes,
  and withholds tuning recommendations until three comparable outcomes exist.
- Observed estate supply from the recorded grid voltage (`supply-history`),
  set against the scheduled outage windows.
- A Now-tab "Solar surplus" row while the battery is full and PV is pinned to
  the load across consecutive refreshes, naming the capped window and the
  day's peak (N23, closed 2026-11-21).
- Capped minutes and peak PV on every finalized day in the daily generation
  ledger, and a 21:00 daily-summary line setting them against the day-ahead
  forecast, so a full-battery day reads apart from a cloudy one without the
  dashboard (N25, closed 2026-11-21). The pin tolerance is the larger of 100 W
  and 5% of load: on 2026-11-20 a 3.7 kW load read 170 W under PV while pinned.
  Re-measured on the retained week, 2026-11-20 is the only capped day (89 min,
  peak 5.4 kW) and it generated 30.9 kWh against a 31.4 kWh forecast, so the
  cap cost little that day; the earlier 24.7-vs-40.1 comparison was a
  mid-afternoon total against a pace, not a weak day.
- A shadow hour-of-day load profile (`load-profile`) compared with the band
  planner's night energy.
- A separate morning-preservation scorecard that models the observed no-Utility
  SOC path, fails closed on incomplete metric windows, and gates the opt-in
  hourly-irradiance solar bridge behind three comparable post-change shadow
  outcomes.

## Priority Queue

Work from the top unless live operational evidence justifies reordering.
P2 and P3 were retired on 2026-11-23 as not wanted; their identifiers stay
unused so older notes that cite them keep pointing at the same work.

### P1. Top-up Decision Quality And Reporting Trust

Goal: make every reserve decision and weekly recommendation explainable before
adding more inverter writes.

The outcome scorecard foundation is implemented in `ops-review`. New top-ups
record structured plan evidence, while historical rows remain supported with
explicitly incomplete classifications. Continue dogfooding it against real
closures and add fixtures for any new trustworthy classification signal.

- Preserve the implemented target-reached, near-target-expiry, insufficient
  Utility/charge, load-overrun, and unknown closure classifications.
- Preserve planned-versus-actual duration, SOC gain, load, implied charge rate,
  and measured grid-import comparisons with metric coverage checks.
- Keep expected safety holds separate from inefficient charging; do not label
  charging avoidable without counterfactual evidence.
- Preserve the morning counterfactual floor/recovery evidence and keep the
  solar bridge disabled unless complete repeated outcomes justify a trial.
- Keep the three-comparable-outcome gate before recommending changes to
  `AUTO_TOPUP_TARGET_SOC`, charge rate, reserve margin, or thresholds.
- Make weekly solar and topup comparisons fail closed when their data windows
  are incomplete.
- Add regression fixtures whenever a production report exposes a new data-shape
  or interpretation bug.

Current concrete steps toward this goal are in Next Up: none for the hold.
N20 closed on 2026-11-22 with the last pre-cut hold's first live run. The
06:00, 06:30 and 06:40 preserve jobs each deferred to the next one, projecting
39.22, 38.65 and 38.11 against the 40% threshold; the 07:00 job, the last
before the cut, switched once at 44% on a 38.0% projection and sized its hold
to 45.86% — the threshold plus the 5.86-point projected drain; the 07:16
completion check closed it at 46% after 16 minutes and the return-sbu switched
back to SBU; the 07:55 return-sbu found SBU already at 44% and the 08:01
watchdog verified at 43%, so the cut started at 43-44%. Two mode writes for the
morning against the 2026-11-19 baseline's eight, one Utility window instead of
four, about 0.56 kWh of grid, and a no-hold counterfactual of about 40% — so
the switch carried the cut three to four points clear of the threshold, and the
projection was about 2 points pessimistic, better than N24's 4.5-point mean.
The deferral had already earned 2026-11-21 three re-decisions and zero writes.
The projection-basis question (N24) was answered on 2026-11-21: the
sample, the hourly profile and net discharge land within a point of each other
on four cut mornings, so the input stays as shipped. N2 closed on 2026-11-19
with the verdict "fewer repeat top-ups": three banded weekday nights each ran
two starts against the 2026-11-09 baseline of three, and the band-vs-live
direction proved unstable, so no live-load cap was added. N19 closed the same
day: the first outage morning after the change started its cut at 43-44%
against the 40% preserve threshold, the first read morning above the line. The
learned charge rate went live on 2026-11-10 at the owner's direction, ahead of
the three-comparable-outcome gate; N1 collected those outcomes after the fact
and closed on 2026-11-13 with the repeats still present, which is why N2 owned
them. N12 closed on 2026-11-18 with three of five outage mornings starting
below the preserve threshold, so the sunrise-target change returned as N19.
N17 closed on 2026-11-20 at the owner's direction ("fix the estimate first",
threshold left at 40): `planning_night_load` prefers the night's hour-of-day
profile (1827 W at the 18:00 horizon against the band's 2028 W, about 1750 W
at 00:00 against 1990 W) and falls back to the bands when any hour lacks three
days, so weekend nights keep the bands until they qualify. They qualified on
2026-11-22 — four weekend dates inside the 8-day window where the 18:00 plan
had two — so tonight's 18:00 plan is the first weekend night sized by the
hour-of-day profile, and N22 holds the one-night comparison against the band
it replaces. The gain is
bounded by the full-charge clamp: an evening window whose completion target is
already 100% ends at the same SOC, and the saving lands on post-midnight windows
(86% to 81% on the 11-19 night, about 1.6 kWh of that window's 1.8 kWh). N16
closed on 2026-11-21 with a week of observed supply windows read from
`supply-history` (507 readings since 2026-11-17T17:36, about one every 10
minutes): eight readable windows across five cut days, every one a cut, and no
`unscheduled-cut`. Every start edge sits within one refresh interval of the
scheduled start (widest 07:55-08:11 against 08:00), and so does every end edge
except one: five of the six windows read on both sides close within a refresh
interval (widest 10:52-11:11 against a scheduled 11:00). The sixth is the 11-20
afternoon window, scheduled to 18:00 and restored between 15:37-15:52 at 97%
SOC: the estate handed supply back two hours early, no job runs after 14:05 that
day so nothing acted on it, and the profile keeps the later end because an
early estate return costs nothing while a profile ending at 15:45 would stop
covering the days the estate runs to 18:00. The 11-21 morning window was still
open at the read. Morning cut starts rose from 39-41% on the N12 mornings to
44-55% after N19 and N17, and read 43-44% again on 2026-11-22 with N20's hold
carrying the pre-cut hour. The `supply-history` caveat stands: it labels every
past day with the profile active now, so read an old edge against the profile
of that morning.

N22 closed on 2026-11-24 with the verdict "no horizon offset", superseding its
own done condition rather than meeting it. Seven cut mornings were read after
N19 and N17: six started at 43-56% against their thresholds, two of them
(2026-11-21 and 2026-11-22) inside a point with the target met, and every one
of the seven was PV-positive through the cut, so the overcast cut that the
condition waited for never arrived and the drain it feared could not be
observed. The exception is 2026-11-24, the first morning since N19 to start
under the threshold at 38% against 40%, and it was not a horizon miss: the
plan asked 170 min from 85% to a 100% completion target whose own arithmetic
wanted 103.4% at window end, closed `topup-expired` one point short on a 24%
taper, and the night then drained 1948 W against 1698 W planned, so a 48%
arrival needed 107.5% at window end. The estimate gate it fed reached 3/3 with
no consistent sign (+16.4%, +16.5%, -12.8% against measured load), which is a
variance floor rather than a tuning signal, so no estimate, threshold or
horizon input changed. The morning read from here is acceptance monitoring:
N24 and N26 keep their watches under Standing Watches, and N5 stays the only
queue item.

N27 closed on 2026-11-24. "Today Remaining" now multiplies today's full-day
Open-Meteo estimate by the median share of a completed day's PV still to come
at the same clock time (last 14 days, at least three valid days with a late
final sample and a snapshot within 90 minutes), instead of splitting the
remaining irradiance at the flat performance ratio; the current irradiance
hour is prorated and the figure reads 0 after sunset. The evidence that forced
it: at 13:50 the linear split showed 13.3 kWh while 24.2 kWh was already
generated and the previous 12 days produced 4.4–6.6 kWh after 14:00 (median
5.3), and the old sum stepped by a whole bucket at each hour boundary. Replayed
against the 2026-11-22/23 snapshots and that day's cached forecast, the shaped
figure reads 7.0 kWh at 14:10 instead of 12.6. Full-day totals are unchanged;
the change is dashboard presentation only, not mode timing.

N37 watch closed on 2026-12-23 (shipped 2026-12-20, PR #175): the clamped
overnight recency blend (`w=0.5`, effective `0.875-1.15x`) logged cleanly and
adapted in the right direction across three consecutive live nights
(`2026-12-21` `x0.91`/`x0.90` -> sunrise `32%`; `2026-12-22` `x1.06` ->
`2314 W` overnight, `8.5 kWh` pre-dawn inverter fallback; `2026-12-23` `x1.15`
clamp -> `2521 W` overnight, fallback trimmed to `6.3 kWh` despite `+200 W`
higher load). No overshoot regressions or unexpected shortfalls; moved to
`Standing Watches`.

N35 watch closed on 2026-12-20 (verdict: leave the 14-day hourly-profile median
as-is): five consecutive nights (`12-12`..`12-16`) ran `>= 1.8 kW` (`1801`–`2350
W`) and met done condition `(b)`, then overnight load stepped back down (`1662`
→ `1519` → `1273 W`) and sunrise arrivals returned to `30%` → `33%` → `40%`.
The `25%` SBU guard was never reached (lowest sunrise `26%`); per the owner's
2026-12-13 decision, no extra grid is added for sunrise margin on `estate-24h`.

N36 decided on 2026-12-15 at the owner's direction: `estate-24h` no longer
starts a late-safety top-up. The evening reserve stays, because the
2026-12-15 night still needed it to stay off the `20%` cutoff. The `03:00`
window that night is what closed the grid relay after the evening charge had
already finished.

N30 watch closed on 2026-12-07 (shipped 2026-12-01 at the owner's direction):
`DRY_SEASON_THRESHOLDS["normal"]` moved from `40.0` to `35.0` in
`growatt_guard/weather.py` (keeping `rainy/cloudy` at `45.0` and `sunny` at
`35.0`) after five measured part-cloud `normal` mornings (`11-19`, `11-20`,
`11-24`, `11-25`, `11-26`) were all PV-positive by ~`08:00`. Verified across
three clean post-deploy `normal` `35%` mornings (`2026-12-02` `39%`/`40%`,
`2026-12-03` `44%`, `2026-12-05` `41%`/`40%`); N5 remains a passive watch in
`Standing Watches` for a natural `topup-complete-deferred` occurrence.

N34 watch closed on 2026-12-07 (shipped 2026-12-04, PR #164): the read-only
`morning-watch` job at `12:20` replaces the daily manual morning read, posting
only when an open watch condition fires. Confirmed in production on release
`6e552e467479` with cron installed and `state/morning_watch.json` recording a
clean `2026-12-06` `12:20` run (`"fired": []`, `"sent": null`). The manual read
now runs when it posts, after a mode-timing change, or weekly.

N26 watch closed on 2026-11-27 (shipped 2026-11-23, PR #138): three
consecutive cut mornings landed within three points of the `07:00` projection
(`3.0` on 11-25, `2.6` on 11-26 with the clamp firing once on a `3316 W`
spike, `1.0` on 11-27), and 2026-11-27 cleared the threshold with zero holds.

N32 watch closed on 2026-11-29 (shipped 2026-11-27, PR #152):
`LOAD_PROFILE_HISTORY_DAYS` (`14` days from the 90 days kept on disk) replaced
the 8-day chart window for hourly-profile readers (`topup.py`,
`load_profile.py`, `modes.py`, and the dashboard Tonight/load-profile views).
Confirmed live on the Saturday `2026-11-28 18:00` plan, which recorded
`planned_load_source=hourly profile median (weekend, 12.67h)` at `1795 W`
instead of falling back to the band planner, with `load-profile` showing both
weekday and weekend hourly totals across 14 days.

N28 watch closed on 2026-11-30 (shipped 2026-11-25 at the owner's direction):
`choose_preserve_threshold` and `analyze_weather_window` now accept
`window_start`, and `next_morning_preserve_target_soc` passes
`window_start=morning` (normalized to `weather_timezone`, failing closed to
`unavailable` if the forecast omits the window) instead of evaluating the
evening's 18:00–22:00 sky. Confirmed live across three clean matching evenings
(`2026-11-26` `40%`/`40%`, `2026-11-29` `45%`/`45%`, `2026-11-30` `45%`/`45%`).

N29 shipped on 2026-11-25 at the owner's direction (Option 2):
`_record_preserve_utility_hold` now always adds `auto_topup_headroom_soc`
(`+3` points) even when `soc < threshold`, while keeping `drain_soc` on the
deferred `soc >= threshold` branch so early under-threshold holds stop
short-cycling bare `39% -> 40%` without over-charging to `48–50%`. Watch stands
under Standing Watches for the next under-threshold preserve morning.

N31 shipped on 2026-11-26 at the owner's direction: the sunny weather category
now tolerates up to `WEATHER_SUNNY_MAX_RAIN_MM` (`0.5 mm`) of total forecast
rain over the lookahead instead of requiring exactly zero, so a clear morning
with a drizzle trace uses the sunny threshold. Watch stands under Standing
Watches.

### P4. Dashboard History And Mobile Polish

Goal: improve investigation and phone use without turning the public dashboard
into a control surface.

Shipped on 2026-11-10: the dashboard is one layout with four tabs (Now, Energy,
Automation, System). The Now tab is the focused first viewport: live solar,
load, grid import, and battery; SOC and runtime; tonight's top-up need; power,
SOC, and 7-day supply charts; and alert rows for bypass, an active hold, stale
data, and skipped automation that render only when they apply. Today's schedule
is a compact table on the Automation tab. The follow-up clean-up is N6 in Next
Up.

Shipped on 2026-11-12: the Energy tab has a month-by-month view. "This Month
by Day" stacks solar and Utility per day with load tick marks, and "Month by
Month" lists solar, load and Utility totals with a day count. Solar history
reaches back to 2026-03-14 from the daily ledger; load and Utility totals start
on 2026-11-12, the day the ledger began recording those counters, because
Growatt exposes only today's values and no history endpoint returns them.

- Preserve that first viewport: new detail belongs on the Energy, Automation,
  or System tab unless it answers what the Now tab is for.
- Add download/export for local metric history.
- Make ambiguous metric source paths easier to inspect next to the numbers they
  explain; they are a single drawer on the System tab today.
- Add safe copy-command panels.
- Extend reconciliation only when reliable new energy counters are available.
- Keep live write controls out until authentication, CSRF protection, and audit
  behavior are designed.

### P5. Outage Planning Assistance

Goal: reduce manual schedule work while retaining human confirmation.

- Parse estate outage notices from text or images into proposed schedule
  overrides.
- Show the exact effective jobs and mode changes before applying a proposal.
- Require explicit confirmation before persisting any proposed override.
- Extend calendar export only when new schedule semantics require it.

### P6. Maintenance And Extensibility

Goal: preserve reliability as payloads, dependencies, and integrations evolve.

- Add public-safe fixtures when new Growatt response shapes are observed.
- Add stricter audit detail for skipped or already-satisfied mode writes.
- Keep package metadata, lock files, the compatibility shim, and
  `verify_local.sh` aligned.
- Add a webhook rotation checklist/helper.
- Introduce a notification-channel abstraction only when a second channel is
  actually wanted.

## Ongoing Guardrails

These are continuous constraints, not standalone backlog projects:

- Keep tests offline and all examples public-safe.
- Keep mode writes idempotent, verified, auditable, and protected by ownership.
- Do not increase Growatt polling frequency without schedule/API accounting.
- Prefer read-only explanation and evidence collection before new automation.
- Keep production changes on the verified PR and atomic deployment path.
- Treat fixture expansion, documentation accuracy, dependency maintenance, and
  secret hygiene as part of every relevant change.

## Later Ideas

These remain intentionally below the active queue:

- Authenticated web controls after dashboard auth, CSRF, and audit design.
- Multi-inverter support with per-device schedules and thresholds.
- Local-first inverter integration if a reliable supported path is proven.
  The known route for the SPF is the Shine stick's own push (an 8-byte header
  with Modbus input-register payloads on TCP 5279, as Epilykos receives it).
  Pointing the stick at our host would cut the cloud path that mode writes use,
  so it needs a relay that forwards to Growatt as well, and it is read-only.
- Rejecting implausible jumps in daily energy counters was considered on
  2026-11-17 and not needed: 248 ledger days showed no spike, and the stale
  carry-over and flat-repeat guards in `daily_generation.py` cover the faults
  seen so far.
- Holding the battery overnight instead of topping it up from the grid was
  considered on 2026-11-17 and dropped by the owner. It would save about 1 kWh
  a night of round-trip loss (about 8 kWh a night goes grid -> battery ->
  house) and some cycle wear, but running the house on SBU overnight keeps it
  isolated from night-time grid voltage swings and gives full cover for an
  unscheduled cut. Revisit only if N16 shows the night grid is consistently on
  and the tariff makes the saving matter.
- A deeper PVOutput comparison view for forecast versus actual production.

## Good First Issues

1. Add quiet-hours configuration and tests for non-critical notifications.
2. Add a semicolon-delimited multi-day PVOutput fixture to the public-safe
   fixture library.
3. Add metric-history download/export with offline tests.
