# Lead score: model card (ANL-08)
built from the 600 past outcomes in the case data pack · version 1

## What it is
A points table, 0 to 100. Each of seven facts adds points, and the points are the lead's score. A lead with 66 or more points is Hot, 51 to 65 is Warm, below 51 is Cold. The table was found with a logistic regression and then turned into whole points, so anyone can add it up by hand. The table is in `config/score_table.json`; `core/score.py` applies it and prints every point with its reason.

## What it may use (L7)
Source, business type, size, email type, GSTIN given, visited pricing page, what the lead asked for.
Left out on purpose: city and city tier (L7 allows city for routing only), name, language, and anything that stands in for them. Also left out: hours to first contact and outcome, because we do not know them when a lead arrives.
The old sheet took points off tier 3 cities. This one cannot: city is not an input. Mean points by tier are 45.8, 44.6 and 44.0, so the score does not sort leads by city either.

## How well it works
Both readings below score every lead with a model that never saw it (out-of-fold). They differ only in which leads are counted.
| Measure | Old sheet | New score |
|---|---|---|
| AUC (1.0 = perfect, 0.5 = a coin toss), all 600 outcomes | 0.57 | 0.65 (spread 0.065) |
| AUC, the 553 leads sales actually reached (the backtest used in the deck and the control room) | 0.575 | 0.659 |
| AUC on its own training rows | n/a | 0.75 (too good, do not quote) |

Win rate out of fold, with the hot cut at 66 points and warm at 51: Hot 23.8%, Warm 18.9%, Cold 10.1%, against 13.7% overall. So Hot leads win about 1.7 times as often as an average lead. The older, rosier figure of 34% for Hot (2.5 times) comes from scoring the same rows the table was built on; do not use it.

Reps who work the best-scored half of the leads reach 69.5% of the wins with the new score and 57.3% with the old sheet. The 90% ranges only just touch (0.641 each), so this is a real but modest gain. At the top 10%, 20% and 30% the two scores are not clearly different. Seven other methods and nested cross-validation gave no honest gain: the limit is the data (7 fields, 82 wins), not the method.

Fast contact matters more than the score in past data: win rate was 27.7% within 2 hours and 5.4% after 24 hours (odds ratio 2.6, 90% range 1.7 to 4.1, after allowing for lead quality). This is an association; only a pilot can confirm it.

## What to say plainly
- It is better than the old sheet, not good. 600 rows and 82 wins are small.
- Only leads that sales contacted are in the data. Leads nobody called are missing, so the table may be wrong for them.
- Free mail gets +6 points, because free-mail leads won more (16.2% against 11.1%). The old sheet gave -10. Many small buyers use free mail; this is a pattern in the data, not a rule we chose.
- Some groups have few rows (for example restaurants), so their points are less certain.
- The table is a stand-in for a ranking. A person decides what to do with a Hot lead.

## Check before use
- Re-run `analysis/score_model.py` when more outcomes arrive.
- Test: `pytest tests` (city never changes the score; every point is explained).
