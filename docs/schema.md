# The open graph: schema

Release 1.0.0, 2026-12-04. Ontology version v1. A script writes this page from the ontology files and the release counts.

## Files

Each file in `data/` holds one JSON object per line.

### `data/documents.jsonl`

| Field | Meaning |
| --- | --- |
| `id` | The document id, such as `letter-1987`. |
| `kind` | `annual_letter`, `owners_manual`, `shareholder_message` and the other kinds. |
| `title, report_year, signed_date, signed_date_precision, author, edition` | Facts about the document. |
| `official_url` | The document on Berkshire Hathaway's website. Read the text there. |
| `file_sha256` | The fingerprint of the file we read, so you can check you hold the same edition. |
| `page_count, passage_count` | Counts. |

### `data/passages.jsonl`

| Field | Meaning |
| --- | --- |
| `id` | The passage id, such as `letter-1987:p0013-9eb6d2a2`. |
| `document_id, ord` | The document, and the passage's order in it. |
| `paragraph_number, page_number, section_heading, part, author` | Where the passage sits, and who wrote it. |
| `char_start, char_end` | Offsets of the passage in our cleaned text of the document. |
| `word_count, text_sha256` | The size and fingerprint of the passage. The text itself is not in the release. |

### `data/nodes.jsonl`

| Field | Meaning |
| --- | --- |
| `id, type` | The item id and its type. Types are listed below. |
| `label, summary` | Our own words. Every label and summary passed the wording check. |
| `origin` | `stated` (the letters say it), `inferred` (the letters support it) or `editorial` (our teaching aid). |
| `status` | `candidate` means models made the item and no person has reviewed it one by one. |
| `report_year, event_time` | The letter year that reports the item, and the date of the event when known. |
| `properties` | Years, counts, enums and ids. For people and companies, also `name` and `aliases`. |
| `properties.occurrences` | The passages where the item appears, as passage ids and years. |
| `provenance` | The pipeline stage, model, prompt name and fingerprint, and run id that made the item. |

### `data/edges.jsonl`

| Field | Meaning |
| --- | --- |
| `id, rel_type, source_id, target_id` | The link, its type and its two ends. |
| `origin, report_year, event_time` | As for items. |
| `properties` | Verification (`standard` or `adversarial`), the letter that tells it, browse order, and `status`. `second_model_checked` means a model made the link and a second model checked it against the passage. `model_made` means a model made the link and code rules checked its form. No person has reviewed links one by one. |
| `provenance` | As for items. |

### `data/evidence.jsonl`

| Field | Meaning |
| --- | --- |
| `id, node_id or edge_id` | The evidence row, and the item or link it supports. |
| `document_id, passage_id, ord, paragraph_number, page_number, section_heading` | Where the evidence is. |
| `char_start, char_end` | Offsets of the span inside the passage. |
| `doc_char_start, doc_char_end` | The same span as offsets in our cleaned text of the whole document. |
| `span_words, span_sha256` | The span's size and fingerprint. Match it against your own copy of the letter. |
| `source_url` | The letter on Berkshire Hathaway's website, with the page where we have it. |

### `data/metrics.jsonl`

| Field | Meaning |
| --- | --- |
| `metric_id, name, unit, definition` | What is measured, such as book value per share. |

### `data/measurements.jsonl`

| Field | Meaning |
| --- | --- |
| `id, metric_id` | One reported value of one metric. |
| `subject_ref, subject_id` | The company or segment as the table names it, and its graph item when we found one. |
| `period_label, period_end` | The period the value covers. |
| `value_text, value, unit, scale` | The number as printed, and as a number in base units. |
| `basis` | How the letter states the value, in our words. |
| `reported_in_doc_id, source_id` | The letter, and the table cell or sentence that reports the value. |
| `is_contemporaneous, restates_id, restate_kind, suspect` | Later restatements, and values we flag as doubtful. |

## Item types

| Type | Layer | Items | Definition |
| --- | --- | --- | --- |
| `Document` | source | 1 | One published source file: an annual letter, the Owner's Manual, the Owner-Related Business Principles, a message to shareholders in a news release, the Chairman Emeritus letter, or (privately, never served) a Partnership letter. |
| `Passage` | source | 1,443 | One to 8 paragraphs that keep one definition, argument, anecdote or case whole through its conclusion (spec 6.1). The unit every evidence span points into. |
| `Person` | meaning | 596 | A real individual who acts, speaks, is assessed, or receives a meaningful mention. |
| `Organization` | meaning | 602 | A company or institution. |
| `Term` | meaning | 41 | A word or expression a reader may need to look up. |
| `Concept` | meaning | 586 | An idea a reader can understand or distinguish. |
| `Claim` | meaning | 2,589 | One dated assertion with its speaker. |
| `Teaching` | meaning | 597 | What someone can learn or practice, its reason, and when it holds. |
| `Framework` | meaning | 63 | A reusable way of reaching a judgment through linked criteria or steps. |
| `Maxim` | meaning | 869 | A compact, memorable saying, kept in its exact words with its true speaker. |
| `Case` | meaning | 625 | An episode or comparison, reconstructed with the detail that carries its lesson. |
| `Theme` | meaning | 120 | A substantive concern that organizes several passages. |
| `Motif` | meaning | 217 | A repeated image, analogy, or way of telling a story. |
| `Dialectic` | meaning | 179 | A shared decision or question with two poles. |
| `Practice` | meaning | 62 | A repeatable action with a trigger and an observable step. |
| `Disposition` | meaning | 99 | A quality of judgment or conduct the passage values or criticizes. |
| `Situation` | meaning | 53 | A recognizable decision, generalized only far enough for a new reader to recognize it. |
| `Question` | meaning | 42 | A durable theoretical, diagnostic or reflective question. |
| `MoatType` | meaning | 15 | A repeatable source of defensibility. |
| `BusinessModelType` | meaning | 25 | How an enterprise serves customers and makes money. |
| `EconomicProfile` | meaning | 6 | A class of business economics. |
| `Principle` | browse | 80 | A node of the browse tree (themes, principles and groups). |

## Link types

| Link | From | To | Links | Direction |
| --- | --- | --- | --- | --- |
| `PART_OF` | Passage | Document | 28 | a_to_b |
| `AUTHORED_BY` | Document, Passage | Person | 16 | a_to_b |
| `MENTIONS` | Passage | Person, Organization, Term | 6,722 | a_to_b |
| `ATTRIBUTED_TO` | Claim, Maxim, Question | Person | 2,874 | a_to_b |
| `HELD_ROLE_AT` | Person | Organization | 326 | a_to_b |
| `HELD_STAKE_IN` | Person, Organization | Organization | 207 | a_to_b |
| `INVOLVES` | Case | Person, Organization | 1,516 | a_to_b |
| `DENOTES` | Term | Concept, Framework, MoatType, BusinessModelType, EconomicProfile | 22 | a_to_b |
| `ABOUT` | Claim, Question, Teaching, Case | Concept, Framework, Person, Organization | 3,901 | a_to_b |
| `GROUNDS` | Claim | Teaching | 804 | a_to_b |
| `EXPRESSES` | Maxim | Teaching | 421 | a_to_b |
| `EXEMPLIFIES` | Case | Teaching, Concept, Dialectic, Framework | 1,046 | a_to_b |
| `USES_MOTIF` | Passage | Motif | 287 | a_to_b |
| `ILLUMINATES` | Motif, Dialectic | Concept, Teaching | 274 | a_to_b |
| `DEVELOPS_THEME` | Claim, Teaching, Case | Theme | 3,700 | a_to_b |
| `HAS_POLE` | Dialectic | Concept, Framework, Teaching, Practice | 263 | a_to_b |
| `QUALIFIES` | Claim | Claim, Teaching, Framework | 202 | a_to_b |
| `REVISES` | Claim | Claim | 55 | a_to_b |
| `COMPARES_WITH` | Case | Case | 49 | symmetric |
| `USED_FRAMEWORK` | Person | Framework | 69 | a_to_b |
| `HAS_CRITERION` | Framework | Concept, Teaching, Practice | 54 | a_to_b |
| `INFLUENCED` | Person | Person | 15 | a_to_b |
| `HAS_MOAT` | Organization | MoatType | 28 | a_to_b |
| `USES_MODEL` | Organization | BusinessModelType | 32 | a_to_b |
| `HAS_PROFILE` | Organization, Case, Concept | EconomicProfile | 5 | a_to_b |
| `NARROWER_THAN` | MoatType, BusinessModelType, EconomicProfile | MoatType, BusinessModelType, EconomicProfile | 4,401 | a_to_b |
| `ADDRESSES` | Teaching, Framework | Situation, Question | 71 | a_to_b |
| `ENACTS` | Practice | Teaching | 31 | a_to_b |
| `CULTIVATES` | Practice | Disposition | 10 | a_to_b |
| `PREREQUISITE_FOR` | Concept | Concept, Framework, Teaching | 146 | a_to_b |
| `OUTCOME_OF` | Claim | Claim | 151 | a_to_b |
| `REPEATS` | Passage | Passage | 33 | a_to_b |
| `OCCURS_IN` | Maxim, Motif, Theme | Passage | 1,745 | a_to_b |
| `APPLIES_TO` | any | any | 619 | a_to_b |
| `CONTRASTS_WITH` | any | any | 262 | a_to_b |
| `DEPENDS_ON` | any | any | 79 | a_to_b |
| `EXPLORE_PARENT` | any | any | 7,454 | a_to_b |
| `FAMILY_OF` | any | any | 8 | a_to_b |
| `PRODUCT_OF` | any | any | 6 | a_to_b |
| `REAFFIRMS` | any | any | 4,042 | a_to_b |
| `RELATED` | any | any | 2,622 | a_to_b |
| `SAME_POINT_AS` | any | any | 14 | a_to_b |
| `SEE_ALSO` | any | any | 369 | a_to_b |
| `SUBSIDIARY_OF` | any | any | 14 | a_to_b |
| `SUCCESSOR_OF` | any | any | 13 | a_to_b |
| `UNIT_OF` | any | any | 17 | a_to_b |

`EXPLORE_PARENT` links make the browse tree. `NARROWER_THAN`, `SEE_ALSO` and `RELATED` come from the clean-up steps that merged twin items and grouped ideas.

## Ids

Every id is a type prefix, a colon and a slug. Ids of people, companies, documents, passages and metrics are readable. Other ids may be a 10-character code, because a readable id could repeat the letters.

## What each field leaves out

The build keeps only the fields on this page. It leaves out every field that could hold letter wording: quotes, exact words, wording variants, qualifiers, reasons, propositions and context notes.
