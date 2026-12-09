# Provenance

This page says where each part of an answer comes from, and how to find Buffett's own words behind a pointer.

## Where each part of an answer comes from

| Part of the answer | Source | Whose words |
| --- | --- | --- |
| Labels, summaries, theme and principle names | The open release, `data/nodes.jsonl` | Ours. Models drafted them, and a check compared them with the letters. |
| Links between items | The graph in Neo4j | Judgements that models made and checks admitted. They can be wrong. |
| Pointers: letter, section, paragraph, page and link | The open release, `data/passages.jsonl` and `data/documents.jsonl` | Facts about the letters. |
| Numbers | The open release, `data/measurements.jsonl` | Facts that the letters report, with the table cell or the sentence. |
| Excerpts | Our public excerpt table, through the graph | Buffett's words. At most 90 words each. |
| Search ranking | The graph's hybrid search | Not text. Scores only. |

The gateway takes every word it says in its own voice from the open release. The graph supplies search, links and pointers. The graph also holds our reasons for each link and short quotes that support each link. The gateway never sends those.

## The provenance line

Every answer has a `provenance` field. It names the release and the graph build, for example release `1.0.0` and build `b20261202T2311g11`. Keep it with any result you save. Ids are stable within a build.

## The wording check

The release build compared every label and summary with every passage of every letter. A field failed when it shared 5 words in a row with a passage, or 5 meaningful words in a row with small words skipped. This release also leaves out fields that are close paraphrases of a passage. The build left out 4,251 fields in all. The gateway serves none of them.

## Resolve a pointer

1. Open the pointer's `source_url`. It is the letter on Berkshire Hathaway's website. For a PDF, the link opens at the page.
2. Find the `section` heading, and count to the `paragraph`.
3. Read the passage.

The open release holds a fingerprint for each passage and evidence span. `scripts/validate_release.py` shows how to check that you found the same words.

## What the gateway leaves out

| Left out | Why |
| --- | --- |
| Letter text, except existing public excerpts | The letters are Buffett's work. We point to them. |
| The wording of sayings | A saying is a pointer and our label. |
| The Partnership letters and the years 1957 to 1970 | The Partnership letters are not among the letters that Berkshire Hathaway publishes. Our notes on those years stay off unless a person turns them on after a review. |
| Our reasons and quotes behind each link | They can repeat the letters. |
| Items made in conversations or by later merging steps | They are not part of the reviewed release. |
