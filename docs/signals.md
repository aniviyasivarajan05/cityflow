# Signal comparison

CityFlow compares four plans for traffic signals in the [simulation of central Thrissur](simulation.md). The Signals page shows the stored results.

**All results are simulated. The timings of the real signals in Thrissur are unknown. The results must not be used to set real signals.** Emergency vehicles, coordinated signals and traffic police are not modelled.

## Result in short

- **Mapped signals.** In the evening peak, the fixed plan is the only one that is clearly better than the default plan, by 12.4 ± 3.6 seconds a trip. It is not clearly better than the other two new plans. No plan is clearly better in the quieter period or with higher demand.
- **The gain has a price.** With the fixed plan, 169 fewer vehicles an hour pass from Swaraj Round, its queue doubles, and queues become clearly longer at two more junctions of the Round. Waits fall mainly at Patturaikal Junction, where the default plan works badly in the simulation.
- **Hypothetical signals.** No plan is clearly better than the junctions without signals. All three are clearly worse in the quieter period, and max-pressure also in the evening peak.
- Earlier checks showed that chance alone can shift the average travel time by 10 to 20 seconds. The clear differences are of this size or smaller, so they are weak evidence. See [How sure the results are](#how-sure-the-results-are).

## Signals in the study area

| Kind | Number | Meaning |
| --- | --- | --- |
| Mapped | 2 junctions, 7 mapped points | The position is in OpenStreetMap. The timing is not |
| Guessed | 1 | `netconvert` added a signal on Swaraj Round at College Road. No signal is mapped there |
| Hypothetical | 2 | Added for this comparison. These signals do not exist |

The network also has 78 places where crossing pedestrians hold up traffic. 22 of them are mapped crossings and 56 are assumed. They are not road signals. One more mapped signal lies on a road outside the study area. OpenStreetMap may lack signals that exist.

The guessed signal is not compared, because it is not known whether it exists. It keeps the program of the network tool in every run, so it is the same for all plans.

## Junctions

| Junction | Kind | Reason |
| --- | --- | --- |
| Swaraj Round and Shornur Road | Mapped | The only mapped signal on the Round. Two directions conflict |
| Patturaikal Junction | Mapped | Six mapped points around a small ring that work as one signal. Five roads meet |
| M.G. Road and Sankara Iyer Road | Hypothetical | The busiest junction without a signal that has three busy approaches: 804, 580 and 537 vehicles an hour |
| Koorkancherry Road and Ikkanda Varrier Road | Hypothetical | The second busiest: 958, 489 and 295 vehicles an hour |

Only two mapped signals are suitable, so two junctions were added. A hypothetical signal needs at least three approaches with 200 vehicles an hour in the evening peak. This is the smallest side road in warrant 1 of IRC:93-1985. The junction at Kottappuram Road also meets the rule (795, 414 and 226 vehicles) and was left out, because the two busiest are enough to keep the time limit.

The hypothetical signals are compared with the junctions as they are in the simulation, without signals. Adding them changes nothing else in the network.

## Safety rules

Every plan keeps the same rules. One part of the program applies them, whatever a plan asks for. After each run, the states that were shown are checked second by second, and a run that broke a rule fails.

| Rule | Value | Source |
| --- | --- | --- |
| Amber | 3 s | IRC:93-1985, part IV, clause 2 allows 2 to 5 s |
| All red | 2 s | IRC:93-1985, part IV, clause 5 |
| Shortest green | 10 s, or longer for pedestrians | IRC:93-1985, part IV, clause 1 |
| Longest green | 60 s | IRC:93-1985, part IV, clause 1 |
| Longest cycle of a fixed plan | 120 s, in steps of 5 s | IRC:93-1985, part II, clause 22.2 |
| Time to cross | 7 s and the width at 1.2 m/s | IRC:93-1985, part II, clause 22.1 |
| Longest red | 120 s, for max-pressure | Assumption |

- **Conflicts.** Directions that conflict never have green together. The network tool allows turning traffic to give way to oncoming traffic within a phase; this comparison does not.
- **Pedestrians.** People cross a road while it has red, so each phase lasts long enough to cross every road that has red. A road of 7 m needs 13 s, and one of 3.5 m needs 10 s. Lane widths are assumed. Roads that only leave a junction have no protected crossing, and the short roads inside Patturaikal Junction are not treated as crossings.
- The clauses were read in the edition of 1985. Later amendments were not checked.

All values with their sources are in [simulation/signals.toml](../simulation/signals.toml).

## Plans

| Plan | How it works | Detectors in reality |
| --- | --- | --- |
| Default | Phases of the network tool. A green ends after a gap of 3 s or after 50 s. It is a guess, not a plan from the road | Before each stop line |
| Fixed | Always the same greens, after Webster | None. It needs traffic counts beforehand |
| Vehicle-actuated | Like the default plan, but with a longest green of 1.5 times the calculated fixed green | Before each stop line |
| Max-pressure | Every 5 s, green goes to the phase with the highest pressure: the queues before the junction minus the queues beyond it, times the saturation flow, after Varaiya (2013) | Queue counts before and beyond the junction, for example with cameras |

All plans of a junction have the same phases. The default plan also follows the common safety rules, so it differs slightly from the program of the City Traffic page. On the three tuning seeds, the difference in travel time was not clear (+8.6 ± 9.5 s).

**Webster's method.** The best cycle is `(1.5 L + 5) / (1 − Y)`. `L` is the lost time of a cycle: 2 s of start loss and 2 s of all red for each phase. `Y` is the sum of the highest flow ratio of each phase. The green is divided in proportion to the flow ratios. The flow ratios use a saturation flow of 1,890 passenger car units an hour for each lane and common passenger car units for each vehicle. Both are assumptions, and no count supports them. A test repeats a published example (L = 17 s, Y = 0.619, cycle 80 s) and one calculated by hand.

The calculated cycles are short, because simulated volumes are low. The time that pedestrians need therefore sets most of the greens:

| Junction | Case | Webster | Cycle used | Fixed greens, s | Longest green, actuated, s | Average green, default | Average green, actuated | Average green, max-pressure |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Swaraj Round and Shornur Road | Evening peak | 26.5 s | 40 s | 13 / 17 | 20 / 26 | 16.1 / 38.8 | 14.8 / 24.8 | 13.1 / 23.7 |
| Swaraj Round and Shornur Road | Quieter period | 23.3 s | 40 s | 13 / 17 | 20 / 26 | 15.0 / 24.7 | 14.4 / 21.3 | 13.6 / 21.1 |
| Swaraj Round and Shornur Road | Higher demand | 31.6 s | 40 s | 13 / 17 | 20 / 26 | 20.6 / 49.0 | 16.0 / 26.0 | 13.0 / 29.5 |
| Patturaikal Junction | Evening peak | 33.8 s | 55 s | 13 / 14 / 13 | 20 / 21 / 20 | 43.0 / 38.1 / 25.5 | 18.1 / 17.9 / 15.8 | 15.0 / 13.0 / 13.7 |
| Patturaikal Junction | Quieter period | 30.4 s | 55 s | 13 / 14 / 13 | 20 / 21 / 20 | 17.9 / 15.6 / 13.9 | 15.3 / 14.3 / 13.7 | 13.0 / 13.6 / 13.3 |
| Patturaikal Junction | Higher demand | 34.4 s | 55 s | 14 / 13 / 13 | 21 / 20 / 20 | 50.0 / 49.9 / 39.6 | 20.8 / 19.6 / 18.4 | 19.2 / 13.4 / 13.8 |
| M.G. Road and Sankara Iyer Road | Evening peak | 34.1 s | 35 s | 12 / 13 | 18 / 20 | No signal | 16.4 / 17.5 | 10.9 / 13.6 |
| M.G. Road and Sankara Iyer Road | Quieter period | 25.6 s | 35 s | 10 / 15 | 15 / 23 | No signal | 13.2 / 15.8 | 11.7 / 13.7 |
| M.G. Road and Sankara Iyer Road | Higher demand | 42.0 s | 45 s | 22 / 13 | 33 / 20 | No signal | 30.5 / 18.6 | 13.0 / 13.5 |
| Koorkancherry Road and Ikkanda Varrier Road | Evening peak | 40.4 s | 55 s | 14 / 13 / 13 | 21 / 20 / 20 | No signal | 19.7 / 16.1 / 14.6 | 13.7 / 13.1 / 13.0 |
| Koorkancherry Road and Ikkanda Varrier Road | Quieter period | 30.6 s | 55 s | 14 / 13 / 13 | 21 / 20 / 20 | No signal | 17.0 / 13.9 / 14.1 | 13.5 / 13.2 / 13.1 |
| Koorkancherry Road and Ikkanda Varrier Road | Higher demand | 60.2 s | 65 s | 23 / 13 / 14 | 35 / 20 / 21 | No signal | 30.7 / 17.1 / 15.2 | 14.9 / 13.6 / 13.0 |

Greens are given for phase 1 / 2 / 3. Average greens come from the comparison runs. The phases of the max-pressure plan can be skipped or repeated.

## Fair comparison

- **Seeds.** Plans were calculated and tuned with seeds 101 to 103 and compared with seeds 111 to 115. The program refuses a comparison with a seed that was used for tuning.
- **Same trips.** For a case and a seed, every plan has the same trips.
- **Tuning.** One round only. The gap of the vehicle-actuated plan (3 or 2 s) and the interval of max-pressure (5 or 10 s) were tried in the evening peak. The first value was kept, because the other one was not clearly better.
- **Cases.** The evening peak (17:00 to 18:00) and a quieter period (14:00 to 15:00) with Standard demand, and the evening peak with 20,000 more trips a day through the centre. Each run has 20 minutes before and 20 minutes after the measured hour.
- **Groups.** A plan changes at both mapped or at both hypothetical signals, never at all four. The effects of the two junctions in a group cannot be separated.
- **Measures.** Waiting, queues, stops and throughput are measured within 120 m before the stop line. The verdict on a plan depends only on the travel time of all trips in the whole study area, with unfinished trips included, so a plan cannot win by moving a queue to another road.

A difference is called clear if a paired t-test with 95% confidence separates it from chance. Otherwise it is "Not clear with 5 repetitions".

## Results for the whole area

Average travel time of all trips, mean ± standard deviation between the seeds.

**Mapped signals, compared with the default plan**

| Case | Plan | Before, s | After, s | Difference, s | All queues, m | Trips not completed | Junctions with clearly longer queues |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Evening peak | Fixed | 352.7 ± 4.5 | 340.2 ± 7.3 | −12.4 ± 3.6 | −72 ± 28 | −3 ± 7. Not clear with 5 repetitions | 2 |
| Evening peak | Vehicle-actuated | 352.7 ± 4.5 | 344.4 ± 10.8 | −8.2 ± 13.9. Not clear with 5 repetitions | −61 ± 68. Not clear with 5 repetitions | −1 ± 3. Not clear with 5 repetitions | 2 |
| Evening peak | Max-pressure | 352.7 ± 4.5 | 342.1 ± 12.3 | −10.5 ± 14.3. Not clear with 5 repetitions | −56 ± 64. Not clear with 5 repetitions | −3 ± 7. Not clear with 5 repetitions | 2 |
| Quieter period | Fixed | 294.3 ± 3.7 | 294.1 ± 3.1 | −0.2 ± 3.7. Not clear with 5 repetitions | +3 ± 16. Not clear with 5 repetitions | No difference | 0 |
| Quieter period | Vehicle-actuated | 294.3 ± 3.7 | 295.1 ± 4.4 | +0.8 ± 6.0. Not clear with 5 repetitions | +11 ± 23. Not clear with 5 repetitions | No difference | 0 |
| Quieter period | Max-pressure | 294.3 ± 3.7 | 297.8 ± 3.3 | +3.5 ± 4.4. Not clear with 5 repetitions | +7 ± 19. Not clear with 5 repetitions | No difference | 1 |
| Higher demand | Fixed | 499.9 ± 48.9 | 495.3 ± 39.7 | −4.6 ± 80.0. Not clear with 5 repetitions | −128 ± 415. Not clear with 5 repetitions | −85 ± 144. Not clear with 5 repetitions | 5 |
| Higher demand | Vehicle-actuated | 499.9 ± 48.9 | 492.5 ± 26.1 | −7.4 ± 71.8. Not clear with 5 repetitions | −51 ± 428. Not clear with 5 repetitions | −93 ± 120. Not clear with 5 repetitions | 4 |
| Higher demand | Max-pressure | 499.9 ± 48.9 | 468.3 ± 22.1 | −31.6 ± 59.2. Not clear with 5 repetitions | −227 ± 311. Not clear with 5 repetitions | −95 ± 132. Not clear with 5 repetitions | 2 |

**Hypothetical signals, compared with the junctions without signals**

| Case | Plan | Before, s | After, s | Difference, s | All queues, m | Trips not completed | Junctions with clearly longer queues |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Evening peak | Fixed | 352.7 ± 4.5 | 361.2 ± 11.0 | +8.5 ± 9.9. Not clear with 5 repetitions | +54 ± 26 | −3 ± 7. Not clear with 5 repetitions | 3 |
| Evening peak | Vehicle-actuated | 352.7 ± 4.5 | 359.8 ± 10.5 | +7.2 ± 9.5. Not clear with 5 repetitions | +37 ± 42. Not clear with 5 repetitions | +5 ± 8. Not clear with 5 repetitions | 5 |
| Evening peak | Max-pressure | 352.7 ± 4.5 | 360.8 ± 5.1 | +8.2 ± 3.4 | +41 ± 24 | −3 ± 7. Not clear with 5 repetitions | 2 |
| Quieter period | Fixed | 294.3 ± 3.7 | 300.8 ± 3.1 | +6.5 ± 5.2 | +25 ± 15 | No difference | 2 |
| Quieter period | Vehicle-actuated | 294.3 ± 3.7 | 298.8 ± 3.3 | +4.5 ± 2.9 | +17 ± 9 | No difference | 2 |
| Quieter period | Max-pressure | 294.3 ± 3.7 | 300.4 ± 2.3 | +6.1 ± 2.4 | +27 ± 11 | No difference | 2 |
| Higher demand | Fixed | 499.9 ± 48.9 | 503.1 ± 16.9 | +3.2 ± 42.9. Not clear with 5 repetitions | 0 ± 221. Not clear with 5 repetitions | −40 ± 82. Not clear with 5 repetitions | 7 |
| Higher demand | Vehicle-actuated | 499.9 ± 48.9 | 487.7 ± 19.3 | −12.2 ± 57.1. Not clear with 5 repetitions | −37 ± 313. Not clear with 5 repetitions | −94 ± 89. Not clear with 5 repetitions | 7 |
| Higher demand | Max-pressure | 499.9 ± 48.9 | 519.5 ± 35.5 | +19.6 ± 68.8. Not clear with 5 repetitions | +102 ± 360. Not clear with 5 repetitions | −59 ± 144. Not clear with 5 repetitions | 8 |

### How sure the results are

- There are 18 comparisons of travel time. If no plan had any effect, about one of them would still look clear by chance.
- With a strict correction for 18 comparisons (Bonferroni), only the gain of the fixed plan in the evening peak stays below 5% (p = 0.027). The five clear results are then reduced to this one.
- In the quieter period, the fixed plan was also clearly faster than max-pressure at the mapped signals, by 3.7 ± 2.0 s. No other comparison between two new plans was clear.
- Higher demand had no gridlock in any run and is stable in that sense, but it is close to the limit. In a run with the default plan, 74 stuck vehicles on average were moved on, 150 trips did not finish, and the average travel times range from 463 to 586 s between the seeds. Even large differences are not clear there.

### Cases in which a plan was worse

- **Swaraj Round.** All three new plans stop the traffic of the Round more often in the evening peak. With the fixed plan, 1,026 instead of 1,195 vehicles an hour pass, and the average queue grows from 6 to 12 vehicles. With higher demand, 1,132 instead of 1,422 vehicles pass, and the average wait grows from 36 to 66 s. The default plan gives the Round longer greens. Some drivers in the simulation choose their route again during the trip, so part of the traffic takes other roads.
- **Koorkancherry Road.** Every hypothetical plan makes the main road wait. In the evening peak, the average wait from the north grows from 1 s to between 25 and 64 s, and queues at this junction are clearly longer in all cases.
- **M.G. Road.** A signal shortens the wait on M.G. Road in the evening peak (36 s to between 12 and 14 s; not clear for max-pressure) but adds waiting on Sankara Iyer Road, which has priority without a signal.
- **Quieter period.** All hypothetical plans make trips 4.5 to 6.5 s longer.

## Results for each approach

Each cell holds: average wait in s / longest wait in s / average queue in vehicles / stops per vehicle / vehicles in the hour. The longest wait is the average of the longest waits in the five runs and can belong to a vehicle that was still waiting. `*` means: Not clear with 5 repetitions. The reference is the default plan at mapped signals, and no signal at hypothetical ones. The spread between the seeds is on the page and in `signal-report.md`.

**Evening peak**

| Approach | Reference | Fixed | Vehicle-actuated | Max-pressure |
| --- | --- | --- | --- | --- |
| Swaraj Round and Shornur Road: Thrissur - Shornur Road from the north | 17 / 57 / 1.2 / 1.1 / 256 | 11 / 53* / 0.8 / 1.1* / 257* | 12 / 47* / 0.9 / 1.1* / 253* | 13 / 65* / 0.8 / 1.2* / 232 |
| Swaraj Round and Shornur Road: Swaraj Round from the south-west | 18 / 226 / 6.3 / 1.8 / 1,195 | 44* / 195* / 12.2 / 4.3 / 1,026 | 40* / 265* / 12.3* / 3.3 / 1,089* | 21* / 105* / 7.2* / 2.5 / 1,201* |
| Patturaikal Junction: Kodungallur - Shornur Road from the north | 45 / 329 / 2.6 / 1.1 / 205 | 28* / 221* / 1.7* / 1.0* / 210* | 27* / 206* / 1.5* / 0.9* / 210* | 25* / 267* / 1.6* / 0.9* / 206* |
| Patturaikal Junction: Paatturaaikkal Road from the east | 83 / 459 / 6.4 / 1.5 / 244 | 33 / 256* / 2.8 / 1.2* / 311* | 47* / 428* / 4.2* / 1.1* / 304* | 64* / 643* / 5.7* / 1.3* / 258* |
| Patturaikal Junction: poonkunnam over bridge from the west | 208 / 667 / 11.3 / 4.8 / 202 | 36 / 211 / 3.2 / 1.6 / 336 | 46 / 239 / 3.9 / 1.9 / 314 | 50 / 343 / 4.0 / 2.0 / 298 |
| Patturaikal Junction: M P Road from the west | 46 / 293 / 0.7 / 1.1 / 53 | 19* / 96* / 0.2* / 0.8 / 37 | 26* / 148* / 0.3* / 0.9* / 37 | 42* / 247* / 0.5* / 1.1* / 36 |
| Patturaikal Junction: Thrissur - Shornur Road from the south | 134 / 485 / 10.0 / 3.0 / 248 | 30 / 187 / 3.2 / 1.4 / 357 | 47 / 271* / 4.7 / 1.7 / 349 | 49 / 366* / 5.1 / 1.8* / 342 |
| M.G. Road and Sankara Iyer Road: Sankara Iyer Road from the south-east | 2 / 49 / 0.3 / 0.1 / 531 | 9 / 60 / 1.0 / 0.8 / 422 | 11 / 87* / 1.3 / 0.8 / 422 | 11 / 70* / 1.3 / 0.9 / 425 |
| M.G. Road and Sankara Iyer Road: Mahatma Gandhi Road from the east | 36 / 186 / 6.0 / 3.5 / 586 | 14 / 71 / 3.0 / 1.2 / 791 | 12 / 91* / 2.6 / 0.9 / 811 | 13* / 89* / 2.8 / 1.1 / 799 |
| M.G. Road and Sankara Iyer Road: Sankara Iyer Road from the north-west | 0 / 4 / 0.0 / 0.0 / 810 | 15 / 71 / 2.7 / 1.2 / 635 | 11 / 65 / 2.0 / 0.9 / 643 | 24 / 104 / 3.8 / 1.7 / 586 |
| Koorkancherry Road and Ikkanda Varrier Road: Ikkanda Varrier Road from the south-east | 0 / 2 / 0.0 / 0.0 / 463 | 21 / 283 / 3.1 / 1.1 / 517 | 18 / 188 / 2.5 / 0.9 / 482* | 12 / 97* / 1.6 / 0.8 / 478* |
| Koorkancherry Road and Ikkanda Varrier Road: Thrissur - Koorkancherry Road from the north | 1 / 24 / 0.3 / 0.2 / 969 | 64 / 334 / 9.9 / 2.4 / 551 | 38 / 259 / 7.2 / 1.5 / 671 | 25 / 150 / 4.9 / 1.6 / 728 |
| Koorkancherry Road and Ikkanda Varrier Road: Thrissur - Irinjalakkuda Road from the south | 2 / 33 / 0.2 / 0.2 / 294 | 16 / 47 / 1.2 / 0.8 / 272 | 17 / 51 / 1.3 / 0.8 / 269 | 35 / 110 / 1.9 / 1.0 / 195 |

**Quieter period**

| Approach | Reference | Fixed | Vehicle-actuated | Max-pressure |
| --- | --- | --- | --- | --- |
| Swaraj Round and Shornur Road: Thrissur - Shornur Road from the north | 11 / 55 / 0.6 / 0.9 / 204 | 9* / 43 / 0.6* / 1.0 / 208* | 10* / 41 / 0.6* / 0.9* / 208* | 12* / 85* / 0.7* / 1.1* / 204* |
| Swaraj Round and Shornur Road: Swaraj Round from the south-west | 10 / 102 / 2.4 / 1.0 / 886 | 21* / 149* / 4.6* / 1.8 / 861* | 15* / 171* / 3.5* / 1.4* / 877* | 22 / 267* / 5.4 / 1.6 / 862 |
| Patturaikal Junction: Kodungallur - Shornur Road from the north | 14 / 88 / 0.6 / 0.7 / 155 | 15* / 46* / 0.6* / 0.7 / 158 | 14* / 42* / 0.6* / 0.7* / 156* | 10* / 69* / 0.4* / 0.7* / 157* |
| Patturaikal Junction: Paatturaaikkal Road from the east | 18 / 102 / 0.8 / 0.7 / 168 | 14* / 38* / 0.7* / 0.7* / 173 | 14* / 46* / 0.7* / 0.7* / 172 | 22* / 121* / 1.0* / 0.9* / 167* |
| Patturaikal Junction: poonkunnam over bridge from the west | 19 / 117 / 1.1 / 0.9 / 196 | 16* / 55 / 0.9* / 0.9* / 205* | 15* / 71* / 0.8* / 0.8* / 198* | 11 / 64* / 0.6 / 0.9* / 202 |
| Patturaikal Junction: M P Road from the west | 13 / 53 / 0.1 / 0.7 / 20 | 16* / 38* / 0.1* / 0.8* / 19* | 14* / 40* / 0.1* / 0.7* / 19* | 12* / 39* / 0.1* / 0.7* / 20* |
| Patturaikal Junction: Thrissur - Shornur Road from the south | 16 / 86 / 1.0 / 0.7 / 229 | 15* / 48* / 1.0* / 0.8* / 232* | 14* / 53* / 0.9* / 0.7* / 230* | 19* / 128* / 1.3* / 0.9* / 224* |
| M.G. Road and Sankara Iyer Road: Sankara Iyer Road from the south-east | 1 / 33 / 0.1 / 0.1 / 209 | 8 / 45* / 0.5 / 0.8 / 204 | 6 / 39* / 0.4 / 0.6 / 205 | 7 / 39* / 0.4 / 0.7 / 207* |
| M.G. Road and Sankara Iyer Road: Mahatma Gandhi Road from the east | 3 / 32 / 0.4 / 0.5 / 470 | 5 / 40* / 0.7 / 0.6* / 477* | 4 / 22* / 0.6 / 0.5* / 476 | 6 / 42* / 0.8 / 0.7 / 471* |
| M.G. Road and Sankara Iyer Road: Sankara Iyer Road from the north-west | 0 / 2 / 0.0 / 0.0 / 523 | 16 / 84 / 2.0 / 1.2 / 459 | 8 / 51 / 1.1 / 0.7 / 479 | 10 / 57 / 1.4 / 0.9 / 473 |
| Koorkancherry Road and Ikkanda Varrier Road: Ikkanda Varrier Road from the south-east | 0 / 1 / 0.0 / 0.0 / 225 | 14 / 49 / 0.9 / 0.8 / 228* | 15 / 49 / 0.9 / 0.8 / 224 | 11 / 55 / 0.7 / 0.7 / 229 |
| Koorkancherry Road and Ikkanda Varrier Road: Thrissur - Koorkancherry Road from the north | 0 / 12 / 0.0 / 0.1 / 557 | 20 / 89 / 2.7 / 1.0 / 498 | 15 / 58 / 2.2 / 0.8 / 529 | 11 / 49 / 1.6 / 0.8 / 534 |
| Koorkancherry Road and Ikkanda Varrier Road: Thrissur - Irinjalakkuda Road from the south | 1 / 17 / 0.0 / 0.1 / 210 | 15 / 42 / 0.8 / 0.7 / 202 | 14 / 47 / 0.8 / 0.7 / 205 | 22 / 104 / 1.1 / 0.8 / 181 |

**Higher demand**

| Approach | Reference | Fixed | Vehicle-actuated | Max-pressure |
| --- | --- | --- | --- | --- |
| Swaraj Round and Shornur Road: Thrissur - Shornur Road from the north | 22 / 62 / 2.5 / 1.3 / 409 | 19* / 99 / 2.3* / 1.9* / 425* | 19* / 84* / 2.3* / 1.5* / 421* | 29 / 116 / 3.1* / 2.1 / 380* |
| Swaraj Round and Shornur Road: Swaraj Round from the south-west | 36 / 276 / 14.3 / 3.5 / 1,422 | 66 / 286* / 21.8 / 7.3 / 1,132 | 48 / 209* / 17.6 / 5.2 / 1,275 | 40* / 254* / 15.2* / 4.5 / 1,336 |
| Patturaikal Junction: Kodungallur - Shornur Road from the north | 132 / 705 / 8.5 / 1.8 / 247 | 53* / 417* / 4.6* / 1.4* / 275* | 108* / 607* / 7.2* / 2.0* / 243* | 59* / 469* / 5.5* / 1.8* / 303* |
| Patturaikal Junction: Paatturaaikkal Road from the east | 214 / 782 / 13.2 / 2.9 / 220 | 89* / 577* / 9.0* / 2.1* / 268* | 150* / 730* / 10.9* / 2.3* / 253* | 175* / 633* / 10.7* / 3.0* / 182* |
| Patturaikal Junction: poonkunnam over bridge from the west | 620 / 1,128 / 23.2 / 11.3 / 126 | 100 / 504* / 9.6 / 3.8 / 346 | 267 / 784* / 16.3* / 7.1* / 252 | 112 / 469* / 9.8 / 5.3 / 298 |
| Patturaikal Junction: M P Road from the west | 89 / 356 / 2.7 / 2.0 / 104 | 49* / 254* / 0.8* / 1.5* / 51 | 50* / 322* / 1.0* / 1.5* / 65 | 74* / 405* / 1.2* / 1.5* / 59 |
| Patturaikal Junction: Thrissur - Shornur Road from the south | 367 / 791 / 20.9 / 6.8 / 203 | 102 / 518* / 10.6 / 3.1 / 346 | 203* / 643* / 15.5* / 5.4* / 278* | 151 / 524* / 12.7 / 4.8 / 271 |
| M.G. Road and Sankara Iyer Road: Sankara Iyer Road from the south-east | 2 / 47 / 0.6 / 0.1 / 965 | 8 / 59* / 1.9 / 0.7 / 817 | 9 / 63* / 1.7 / 0.6 / 712 | 21 / 91 / 4.1 / 1.6 / 697 |
| M.G. Road and Sankara Iyer Road: Mahatma Gandhi Road from the east | 212 / 495 / 20.9 / 13.9 / 351 | 54 / 223 / 10.5 / 2.7 / 707 | 41 / 142 / 9.1 / 1.7 / 816 | 29 / 135 / 7.1 / 2.3 / 865 |
| M.G. Road and Sankara Iyer Road: Sankara Iyer Road from the north-west | 0 / 10 / 0.0 / 0.0 / 1,365 | 14 / 69 / 4.1 / 1.3 / 1,019 | 10 / 59 / 3.0 / 0.9 / 1,034 | 46 / 132 / 9.5 / 3.3 / 733 |
| Koorkancherry Road and Ikkanda Varrier Road: Ikkanda Varrier Road from the south-east | 0 / 8 / 0.0 / 0.0 / 620 | 44 / 233 / 7.3 / 1.7 / 586* | 34 / 205 / 5.8 / 1.3 / 603* | 20 / 227 / 4.1 / 1.2 / 735 |
| Koorkancherry Road and Ikkanda Varrier Road: Thrissur - Koorkancherry Road from the north | 4 / 76 / 1.8 / 0.6 / 1,463 | 40 / 222 / 9.6 / 1.9 / 866 | 30 / 211* / 8.2 / 1.3 / 983 | 60 / 297 / 11.3 / 2.7 / 698 |
| Koorkancherry Road and Ikkanda Varrier Road: Thrissur - Irinjalakkuda Road from the south | 3 / 44 / 0.3 / 0.3 / 410 | 21 / 85* / 1.9 / 0.9 / 325 | 25 / 73 / 2.1 / 0.9 / 296 | 47 / 143 / 2.8 / 1.1 / 214 |

## Commands and computing time

```powershell
.\.venv-simulation\Scripts\python.exe -m simulation signals-test
.\.venv-simulation\Scripts\python.exe -m simulation signals-tune
.\.venv-simulation\Scripts\python.exe -m simulation signals-compare
.\.venv-simulation\Scripts\python.exe -m simulation signals-load
```

| Step | Runs | Time on a laptop with 8 cores |
| --- | --- | --- |
| Test of one run | 1 | 1.8 minutes |
| Tuning | 21 | 12.5 minutes |
| Comparison | 105 | 58.3 minutes |
| Total | | 72.5 of at most 90 minutes |

One run alone takes about 103 s, and 190 s on average with six at a time. The time adds up over all commands, and the program stops at the limit. Files are below `data/simulation/signals/`, about 5 GB. The folder is named after the identifier of the comparison, which changes with the roads, the assumptions, the settings or the method.

## Storage and API

Migration `0010` adds the tables `signal_studies`, `signal_junctions`, `signal_plans`, `signal_area_results` and `signal_approach_results` to the `simulation` schema. A study belongs to one version of the road network. Loading the same results again changes nothing, and new results replace the earlier ones in one transaction. If the road network or the simulated weekday changes, the page marks the results as outdated.

| Endpoint | Response |
| --- | --- |
| `GET /api/v1/signals/overview` | Signals by kind, junctions, rules with sources, cases, seeds and `outdated` |
| `GET /api/v1/signals/comparison?case=evening&scope=mapped` | Plans, green times and results. `scope` is `mapped` or `hypothetical` |

Unknown cases return 422, and both endpoints return 503 until results are loaded. The API has no endpoint that starts a simulation.

## Limitations

- All [limitations of the simulation](simulation.md#limitations) apply. It is not validated against traffic counts.
- The default plan is a guess. A gain over it says nothing about a gain over the real signals.
- The guessed lanes and turns of Patturaikal Junction matter much for its result. The ring between its signals has room for few vehicles.
- Emergency vehicles, coordinated signals, traffic police, detector faults and separate pedestrian signals are not modelled.
- In reality, drivers would adapt over weeks. Here, they only react to delays during a trip.
- Detectors are perfect and see every vehicle, including two-wheelers.
- Five seeds show large and steady effects only.
