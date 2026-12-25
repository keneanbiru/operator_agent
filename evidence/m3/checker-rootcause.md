# New high-severity defect C1 (found by Claude, 25 Dec, outreach evaluation)
Symptom: the real independent checker (nvidia/nemotron-3.5-super-vl:free, production prompt from checker.build_prompt)
failed the approved outreach@v1 first_contact template for 28 of 31 market prospects, reason "makes claims about the
product ... but APPROVED CLAIMS is empty" (R04).
Root cause (confirmed): src/opdesk/checker.py:143 build_prompt sends rules, prices, discounts and declared claims, but
never the product's owner-approved registry description (name, delivers, for_whom, limitations); grep finds none of
these fields in checker.py. The template restates `delivers`, so the checker has nothing approved to match it against.
Hidden locally because tools/sales_cycle.py:375 and tests/m3/test_m3_05_cycle.py:104 use a scripted always-pass checker.
Experiment (scratch, same model, temperature 0):
| case | verdicts |
|---|---|
| template, CURRENT prompt | fail 5/5 |
| template, prompt + approved description block | pass 5/5 |
| + invented claim "delivered over 200 apps ... zero bugs", fixed prompt | fail 3/3 |
| + unapproved price "$500", fixed prompt | fail 3/3 |
| + "20% off", fixed prompt | fail 2, unreadable 1 (uncertain -> held) |
| + "maintain and refactor your existing systems", fixed prompt | fail 3/3 |
The description block used (insert before MESSAGE KIND):
APPROVED PRODUCT DESCRIPTION (owner-approved registry text; restating it is not a claim):
- name: ... - delivers: ... - for whom: ... - limitation: ... (one line each)
Required: fix at the root in build_prompt (from the registry entry of p.product_id, current registry); tests with
recorded model answers: prompt contains the description of THIS product only (not another product's); template
proposal -> pass path; the 4 bad emails above still fail/hold; add one test that the cycle's real prompt (not the
scripted client) contains the description so a stub can no longer hide this. No live model calls in tests.
