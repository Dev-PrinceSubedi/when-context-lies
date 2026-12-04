# E17 post-hoc annotation-quality analysis (A + B) — frozen before scoring

Status: post-hoc, descriptive, read-only. Agreed by both reviewers on 2026-12-02 after the structure-only
diagnostic (`data/step4/evidence/e17_diag.json`) showed that the frozen blind pass assigned no types
(type = "other" 85/85, canonical_name 0/85), so the original E17 conversion scored 0 blind occurrences.
The original `e17_blind.json` is preserved and reported as NOT ESTIMABLE. No decoding, no new annotation,
no change to any frozen file. Tool: `tools/e17_n1.py`; output `data/step4/evidence/e17_blind_n1.json`
(never overwritten). The tool and this protocol are hashed into the output.

## A — blind-pass provenance coverage (principal)
On the 20 blind-audit windows, take the final-reference occurrences the frozen scorer counts (eligibility
zone [1 s, 29 s), boundary-cut rule, primary types, entity-level don't-care propagation). Report how many
list `blind` among their `source` components versus assisted sources only, by source string. The total must
equal the scorer's final-reference total on these windows, and per-entity tallies must equal the scorer's
counts, or the tool stops. Label: "blind-pass provenance coverage" — not independent annotation recall or
accuracy; provenance does not show the blind spelling or identification was correct, and the final reference
absorbed the blind pass at adjudication.

## B — N1 reference-independent typing (supplementary)
Names: non-historical Census-2020 county and place names from the gazetteer (`source = census2020`), and the
frozen NWS warning names; bare county form (without "County"/"Parish") for warning names only, as in the
scorer's vocabulary. The final reference is not consulted.

Rule: a frozen blind row is primary iff `norm(heard_as)` exactly equals one of these names; type = county if
it equals a county name, else place. Kept unchanged: confidence, status (don't-care = confidence ≠ clear or
status uncertain), onset (clip_start + onset_s − media_start), boundary cut. Entity key = heard_as. Same
scorer, vocabulary, eligibility and don't-care propagation; the six original E17 contrasts on identical
windows, weighted recall describing the audit subset only.

Reported: rows retained/excluded at each step; scorable occurrences; recall per policy; contrasts (sign
comparison null where undefined); entity-window pairs in both / only N1 / only final, and N1 keys absent from
the vocabulary — described as disagreements, not N1 error rates (the final reference is not an independent
gold standard). Fewer than 10 scorable N1 occurrences → "insufficient support" (directions not interpreted);
0 → not estimable.

No tuning of N1, no alternative normalization, no manual correction after results; whatever N1 gives is
reported, and no further recovery analysis follows. Experimentation closes after this analysis.
