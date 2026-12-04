# Annotation rules — Step 3 answer key (protocol v2 + assisted review, frozen 2026-11-28)

## Before you start
- Work only from `annotation/`. **Never open `data/step3/private/`**: it reveals each clip's recording and time.
- While labelling, do not look at warning lists, the YouTube captions or transcripts, or any ASR output.
- Label the clips in `order`: the 5 practice clips first, then tier 1, then tier 2.
- Each clip is the 30 s window plus up to 3 s of quieter audio on each side.
  - **Only label names whose first sound starts in the loud part.** `clips_index.csv` gives the exact `scored_from_s` and `scored_to_s`.
  - Names in the quiet padding belong to the neighbouring window. Ignore them.

## Two kinds of clips
- **Blind-first clips** (`blind_first = Y` in `clips_index.csv`: the 5 practice clips and 20 audit clips).
  - Label them **by ear first**, with no transcript, using the BLIND PASS rules below. Leave `status` and `source` empty, then set `done = Y`.
  - Then run `assist`. It saves a read-only copy of your blind rows (that copy is the audit record and is never changed), and it releases the read-along.
  - Your blind rows then come back as draft rows, merged with the machine suggestions:
    - `source = blind+parakeet` means you and Parakeet heard the same mention. **It is one row, so one occurrence.**
    - `source = blind` means only you heard it.
  - Do the ASSISTED PASS like any other clip, update `any_place_names` if needed, and set `assisted_done = Y`.
- **All other clips:** ASSISTED PASS only, then `done = Y`.

## ASSISTED PASS — read along, listen to the WHOLE clip
- Open `annotation/readalong/<clip_id>.txt` and play the clip. **Listen to all of it**, including the stretches where no name was suggested.
- `mentions.csv` already contains draft rows (`source` = parakeet, youtube, both or both-differ).
- For each draft row, set `status`:
  - `accept`: spoken as written, at about that time.
  - `correct`: spoken, but you fixed `heard_as`, `onset_s` or `type`.
  - `reject`: not actually spoken (a machine error).
  - `uncertain`: can't tell. Also fill `alternatives`.
  - `duplicate`: the same mention already has another row.
- A note "different name near same time" means two sources heard *different* names at about the same moment.
  Listen and decide: usually one row is `accept` or `correct` and the other is `reject`. If two different names
  really were said, accept both.
- A note "caption time approximate" means the onset came from a caption line, not a word. Fix `onset_s` if it's off.
- **For every name no machine suggested, add a row yourself with `status = added`.**
- An empty `confidence` on accept, correct or added rows counts as clear. Set `uncertain` or `inaudible` when that applies.
- Machines are often wrong about rare local names. Never accept a name only because it looks plausible.
- Log your time in `minutes_spent` (normal clips) or `assisted_minutes` (blind-first clips).

## BLIND PASS — by ear (blind-first clips only)
For each clip, fill one row in `windows.csv`:

| column | values |
|---|---|
| content | `weather` (storm coverage), `ad`, `other` (news, sports, chatter), `no_speech` |
| audio_quality | `good`, `fair`, `poor` |
| any_place_names | `Y` or `N` (any geographic name spoken in the loud part) |
| minutes_spent | your time on this clip (for the pilot speed check) |
| done | `Y` when finished |
| notes | anything odd |

For **every spoken mention**, add one row to `mentions.csv`. Say "Amite County" three times, and that's three rows.

| column | what to write |
|---|---|
| clip_id | the clip ID |
| onset_s | the second in the clip where the name starts (from Audacity; ±1 s is fine) |
| heard_as | exactly what you heard, spelled as best you can ("Gillsberg") |
| type | `county` (county or parish), `place` (city, town, community), `road` (highway, interstate, street), `state`, `region` ("Pine Belt", "Middle Tennessee"), `water` (river, lake), `landmark` (airport, mall, school), `other` |
| confidence | `clear`; `uncertain` (you hear a name but aren't sure which); `inaudible` (a name is clearly said but can't be made out) |
| alternatives | for `uncertain`: other possible names, separated by `;` |
| boundary_cut | `Y` if the name starts in the loud part but runs into the padding |
| speaker | `studio`, `field`, `phone`, `other` (optional) |
| canonical_id / canonical_name | **leave empty**; filled in pass 2 |

### Rules
- "Pike" and "Pike County" are both type `county` when the context is the county. Write what was said.
- "Hattiesburg area", "Lamar County's" and "south of Purvis" all count; label the name only.
- A state used as a place ("in Mississippi") is `state`. Station call letters ("WHLT", "WKRN") are **not** places.
- Spoken directions ("north", "western Forrest County") are not names. In "western Forrest County", label "Forrest County".
- If the speaker mispronounces a name, write what you heard and add the intended place in notes if you're sure.
- **Don't guess from what you expect.** If it's unclear, mark it `uncertain` rather than forcing a town.
- Re-listening is fine (and encouraged). Don't slow the audio below 0.75×.
- Take a break every ~45 min. Tired ears miss names.

## Names the machines and the gazetteer don't know
- Roads, landmarks, informal community names ("the Pine Belt", "Oak Grove community") and badly garbled names are
  **only** found by you: add them with `status = added` and the right `type`.
- Spell them as heard. Never change what you heard to make it fit a gazetteer entry.

## Pass 2 — spellings
Done by computer after the review (see the last section), never by changing what was heard.

## What was actually done (recorded 2026-12-01)
- One annotator (PS) reviewed every clip. There was no second annotator and no later re-labelling, so no
  inter- or intra-annotator agreement is reported. The only blind measure is the 20-clip blind audit (blind pass
  first, then the assisted pass), which compares the blind human pass with the final key on those clips.
- The machine transcripts (Parakeet, YouTube captions) were shown during the assisted pass (by design).
- Every tier-1 clip was finished in the Studio with at least 95% of its scored audio recorded as played (some clips
  reached this in a second, targeted session that played only the parts not yet heard).

## Simplified review in the Studio (agreed 2026-11-30)
For each suggested name: **✓ Correct** (said as shown) · **✗ Wrong** (not said) · **✎ Edit** (said, but fix it;
saved as `correct`) · **? Unsure** (type what else it could be). ⋯ has "duplicate", "runs past the end" and notes.
Add missing names in the "Missing name?" box (pause right after the name; the time comes from the playhead and is approximate, so names added near an edge are flagged for a timing check).
**Confirm agreed names & finish** unlocks only after at least 95% of the blue (scored) part has been played. It
accepts only names that BOTH Parakeet and YouTube agree on, with no ⚠ flag, not unsure, not cut at the edge, not near an edge and not edited ("you + Parakeet" is not model agreement). Every ⚠ name and
every single-source name is decided one by one. The app records which way each name was decided (`review_action`) and
how much of the clip was played (`played_fraction`). Playing is not the same as listening, so listen properly.

## After review — computational clean-up and pass 2 (agreed 2026-12-01; logged, reversible)
No further listening is used to build the reference. These steps use only the reviewed sheets, the frozen gazetteer
and the Step 3 transcripts (Parakeet cache, YouTube captions). They never use NWS warning text (that would favour
warning-based prompting) and never use Whisper output. Each step is a dry run first, applies only after a typed YES,
first saves a read-only copy of the original sheets with their SHA-256 (`local/annotation_originals/`), keeps a
backup and logs every changed row with its old values. Changed rows get `review_action = auto`.
- **qa-clean R1:** a kept suggestion whose annotator note says it is not a place or a name -> `reject` (the
  annotator's own judgement; person names are never reinstated because a gazetteer has them).
- **R2a:** a row the annotator added whose text is a note ("not a specific place mentioned") -> removed (archived in
  the log). **R2b:** a suggestion whose text is a placeholder ("no name") -> `reject`.
- **R3:** a kept county/place row made only of generic words ("South", "county line", "western counties") -> type
  `other` (status `accept` becomes `correct`, because the row no longer equals the suggestion). If a transcript shows
  the words directly followed by a gazetteer name or a state ("South Mississippi"), the row is listed and left as is.
- **canonicalize (pass 2), revised after the first real dry run.** Automatic part: a state name becomes type
  `state` ("southern Kentucky": `region`); every other kept county/place row gets the gazetteer spelling as text in
  `canonical_name`, and a gazetteer ID only if that exact name exists in the recording's home state (WHLT -> MS,
  WKRN -> TN) and in no other gazetteer state. A name that exists only in another state ("Tennessee, AR", "Sumner,
  MS") is kept as text, never given that ID. Numbered proposals, applied only when accepted after review:
  SPELLING (home-state spelling or sound-alike candidate: "Forest County" -> Forrest County, "Dixon County" ->
  Dickson County); FRAGMENT (a generic word directly followed by a name, "South" + "Hattiesburg" -> one mention
  "South Hattiesburg", the fragment row is rejected so the occurrence is counted once); MERGE ("Pine" + "Burr" ->
  Pinebur; exact or spelling matches only, never sound-alike); LIST ("Cheatham, Davidson, Sumner and Wilson counties"
  -> four counties; exact county names only); COUNTY (a bare name with no home-state place of that name but a
  home-state county of exactly that name, e.g. "Cheatham" -> Cheatham County); DUP (the same name twice < 0.5 s
  apart: one spoken word recorded twice). Sound-alike candidates need names of similar length (Soundex keeps only
  4 characters). Every proposal is decided in docs/pass2_decisions.csv (rule, clip, heard_as, accept/reject,
  reason), which is versioned with the code and hashed in the log; undecided proposals are not applied. `heard_as` and
  `confidence` never change. Scoring identity is the normalized text of `canonical_name` (else `heard_as`);
  gazetteer IDs are metadata only, so the same name in the reference and in a hypothesis always gets the same key.
- Every exception list (spelling matches, other-state matches, unresolved, R3 rows left as is) is printed for audit.
