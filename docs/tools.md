# The tools

The gateway has 10 tools. Each tool only reads. No tool accepts a free-form database query.

## What every answer holds

Every answer is one JSON object with these fields:

| Field | Meaning |
| --- | --- |
| `tool` | The tool's name. |
| `notes` | Short advice on how to read and use the answer. |
| `provenance` | The release, the graph build and the licence. Keep it with any result you save. |
| `disclaimer` | No affiliation with Berkshire Hathaway or Warren Buffett's estate. Not investment advice. |
| `truncated` | Present and `true` when the gateway cut a list to keep the answer under 16,000 characters. |

## Items and pointers

An **item** is one node of the graph: an idea, a lesson, a case, a saying, a person or a company. Each item has:

| Field | Meaning |
| --- | --- |
| `id` | A stable id, such as `concept:book-value`. Pass it to `get_item`. |
| `type` | The item type, such as `Concept`, `Teaching`, `Case` or `Maxim`. [schema.md](schema.md) lists every type. |
| `label`, `summary` | Our own words. They are never a quote. A saying has a label but no summary. |
| `year` | The year of the first letter that reports the item. |
| `origin` | `stated` (the letters say it), `inferred` (the letters support it) or `editorial` (our teaching aid). |
| `status` | `candidate` means models made the item, and no person has reviewed it one by one. |

A **pointer** says where to read Buffett's words. It never holds them. Each pointer has:

| Field | Meaning |
| --- | --- |
| `document_id`, `document`, `year` | The letter's id, its title and its year. |
| `section`, `paragraph`, `page` | Where the passage sits in the letter. |
| `source_url` | The letter on Berkshire Hathaway's website. For a PDF, the link opens at the page. |
| `passage_id` | The passage id, the same as in `data/passages.jsonl`. |
| `char_start`, `char_end` | The span inside the passage, when the graph knows it. `doc_char_start` and `doc_char_end` give the same span in the whole document. |

## The tools

### `search_ideas`

Finds ideas, lessons, claims, practices and cases. The search uses meaning, names and keywords together. Start here.

| Argument | Meaning |
| --- | --- |
| `query` | A question or a topic, such as "how to judge a manager". At most 500 characters. |
| `types` | Optional. Item types to keep, such as `["Teaching", "Case"]`. |
| `limit` | Optional. Default 6, maximum 12. |

The answer holds `items`, a list of items.

### `get_item`

Opens one item.

| Argument | Meaning |
| --- | --- |
| `item_id` | An id from another tool. |
| `limit` | Optional. The neighbours to show for each link type. Default 6, maximum 25. |

The answer holds `item` with these extra fields:

- `evidence`: up to 3 pointers to the passages that best support the item.
- `neighbours`: linked items, grouped by link type. Each link gives the other item, the direction, the year and one evidence pointer.
- `browse_children`: for a theme or a principle, the items under it.
- For a saying: `speaker`, `occurrences` and `wording: null`.

### `list_themes`

Lists the browse tree. Without an argument, it lists the top themes. With a theme, it lists the principles under that theme, each with up to 3 example items.

| Argument | Meaning |
| --- | --- |
| `theme` | Optional. A theme or principle id, or words from its label. |
| `limit` | Optional. Default 30, maximum 30. |

Principles are our editorial groupings. They are not Buffett's own list.

### `trace_idea`

Shows how a view developed across the letters.

| Argument | Meaning |
| --- | --- |
| `topic` | An idea or a view, such as "share repurchases". |
| `year_from`, `year_to` | Optional. Letter years. |

The answer holds:

- `idea`: the item whose timeline the gateway found.
- `steps`: one step for each letter that discusses the idea, oldest first. Each step has the letter, the graph's change label and, where possible, one evidence pointer.
- `changes`: claims about the topic, with the links that join them to earlier or later claims.

The change labels are `earliest`, `repeated`, `qualified`, `revised`, `restated` and `outcome reported`. A `null` label means the graph has no label for that step. Do not describe a change that the graph does not label. Read both letters first.

### `find_sayings`

Finds sayings and maxims by their subject.

| Argument | Meaning |
| --- | --- |
| `query` | Words about the saying or its subject, such as "Noah's ark". |
| `speaker` | Optional. Keep sayings by this speaker. |
| `limit` | Optional. Default 6, maximum 12. |

Each saying has our label, the true `speaker`, up to 8 `occurrences` (pointers) and `wording: null`. The gateway never serves the wording. Many sayings in the letters come from other people. Always name the true speaker.

### `cases_and_lessons`

Connects things that happened with what they teach.

| Argument | Meaning |
| --- | --- |
| `query` | A situation or a decision, such as "buying a weak business because it is cheap". |
| `limit` | Optional. Default 6, maximum 8. |

Each case has `lessons`: the ideas the graph links to it. Each lesson has `cases`: up to 3 cases that show it. Each item has one evidence pointer.

### `people_and_companies`

Opens a person or a company.

| Argument | Meaning |
| --- | --- |
| `name` | A name, such as "Charlie Munger" or "GEICO". An exact name or alias wins over a search match. |
| `limit` | Optional. Default 6, maximum 25. |

The answer holds `item` with `related` (roles, stakes, cases and other links, by year). A company also has `numbers_available`: the metrics the letters report for it, with the years. `other_matches` lists other people or companies with similar names.

### `company_numbers`

Gives the numbers the letters report.

| Argument | Meaning |
| --- | --- |
| `company` | Optional. A company name or id. Default: Berkshire Hathaway. |
| `metric` | Optional. A metric, such as "float" or "book value per share". Without it, the tool lists the company's metrics. |
| `year_from`, `year_to` | Optional. Years of the period. |
| `limit` | Optional. Default 50, maximum 60. |

Each value has:

- the period, the number as printed and as a number, the unit and the basis;
- `reported_in`: the letter that reports it;
- `source_cell`: the table cell or sentence;
- `same_year_report`: `false` means a later letter restated it;
- `doubtful`: `true` when our checks found a problem with the value.

Later letters often reprint old figures. The release links each reprint to the value it repeats. The tool shows the first printing and leaves out the reprints. A note gives the count. One period can still have 2 values when the letters state it on 2 bases, such as a yearly average and a rounded total. The `basis` field tells them apart.

### `find_where_he_wrote`

Points to the places in the letters that discuss a topic.

| Argument | Meaning |
| --- | --- |
| `query` | A topic or a question. |
| `year_from`, `year_to` | Optional. Letter years. |
| `document` | Optional. One letter, such as `letter-1987`. |
| `limit` | Optional. Default 6, maximum 8. |

Each result is a pointer with a `score`. Where our public excerpt table holds an excerpt for the passage, the result adds `excerpt`:

| Field | Meaning |
| --- | --- |
| `text` | Buffett's words. At most 90 words. |
| `words` | The word count. |
| `cut` | `true` when the gateway shortened the excerpt to fit the answer's budget of 450 excerpt words. |

Most passages have no public excerpt. Then the result says so, and you read the passage at `source_url`.

### `about_this_graph`

Takes no arguments. It gives the release, the graph build, the letter years, the counts by type, the rules, the limits, the licence and the contact address.

## Errors

A tool error starts with a code in brackets:

| Code | Meaning |
| --- | --- |
| `[invalid_argument]` | An argument is empty, too long or of the wrong kind. The message says which. |
| `[timeout]` | The tool took longer than 15 seconds. Try a narrower question. |
| `[unavailable]` | The graph did not answer. Try again in a minute. |

## Limits

| Limit | With a key | Without a key (when the sign-in-free mode is on) |
| --- | --- | --- |
| Requests a minute | 60, with bursts of 20 | 20, with bursts of 10 |
| Requests a day | 5,000 | 500 |
| Requests at the same time | 4 | 2 |

Over a limit, the gateway answers with HTTP status 429 and a `Retry-After` header.
