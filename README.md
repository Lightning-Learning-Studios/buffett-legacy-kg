# Buffett Legacy Open Knowledge Graph

Warren Buffett wrote to Berkshire Hathaway's shareholders every year for almost 60 years. This project maps how he thought: his ideas, the lessons he drew, the cases behind them, the people and companies, and the numbers he reported. The letters are the evidence. The subject is what a reader can learn from his thinking.

This repository holds two things:

- **The gateway.** A read-only server for AI assistants and programs. It speaks the Model Context Protocol (MCP), the standard way for an assistant such as Claude or ChatGPT to call outside tools.
- **The data format.** [docs/schema.md](docs/schema.md) describes the open release the hosted gateway serves. This repository holds the code only; the hosted gateway serves the data.

The project is independent. It is not affiliated with Berkshire Hathaway or Warren Buffett's estate. It is not investment advice.

## What you can ask

| Tool | What it does |
| --- | --- |
| `search_ideas` | Finds ideas, lessons, claims and cases by meaning, names and keywords. Start here. |
| `get_item` | Opens one item with its evidence pointers and its neighbours. |
| `list_themes` | Lists the top themes of his thinking and the principles under each. |
| `trace_idea` | Shows how a view changed across the years, oldest first. |
| `find_sayings` | Finds a saying by its subject. It gives our label, the speaker and where the letters use it. |
| `cases_and_lessons` | Connects things that happened with the lessons the graph links to them. |
| `people_and_companies` | Gives a person's or a company's roles, stakes and cases by year. |
| `company_numbers` | Gives the numbers the letters report for a company, by year. |
| `find_where_he_wrote` | Points to the places in the letters that discuss a topic. |
| `about_this_graph` | Gives the release, the counts, the rules and the limits. |

[docs/tools.md](docs/tools.md) describes every argument and answer. [docs/cookbook.md](docs/cookbook.md) works through 10 questions.

## The rules the gateway keeps

The gateway enforces these rules in its code, and tests check each one.

1. **No letter text beyond short public excerpts.** The gateway serves pointers: the letter, the year, the section, the paragraph and a link. It adds an excerpt only where our public excerpt table already holds one. An excerpt is at most 90 words. One answer holds at most 450 excerpt words.
2. **Sayings come as pointers.** A saying has our own label and its true speaker. The wording stays in the letter.
3. **Our words are marked as ours.** Labels and summaries are our own words. A build check confirmed that no label or summary repeats 5 words in a row from the letters.
4. **The Partnership years stay out.** Items from 1957 to 1970 and our notes on the early years are off by default. Partnership letters are never pointed to or excerpted.
5. **Every answer says where it comes from.** Each answer carries a provenance line with the release and the graph build.
6. **Every answer is bounded.** Each answer is at most 16,000 characters. No tool runs a free-form database query.

## Connect

The hosted gateway is at `https://buffett-legacy-kg-gateway-production.up.railway.app/mcp`. It needs a free key: sign in at https://www.lightningstudios.ai/buffett-legacy/open-kg and create one. It works at once. [docs/quickstart-mcp.md](docs/quickstart-mcp.md) shows how to connect Claude, ChatGPT, other MCP clients and `curl`.

## Run it yourself

You need Python 3.11 or later and access to a copy of the graph in Neo4j.

```bash
pip install -e '.[dev]'
cp .env.example .env     # then fill in the Neo4j settings
python -m pytest -q      # the tests need no database
set -a; . ./.env; set +a
MCP_TRANSPORT=http python -m gateway.server
```

The tests use a small made-up release and a fake graph store. They need no network and no letters.

## Licences

| Part | Licence |
| --- | --- |
| The code | Apache-2.0 ([LICENSE](LICENSE)) |
| Our data: labels, summaries, links, metric definitions and measurements | CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/) |
| The letters | Not included. Read them on Berkshire Hathaway's website. |

Credit the data like this: *Data from the Buffett Legacy Open Knowledge Graph by Lightning Studios (https://github.com/Lightning-Learning-Studios/buffett-legacy-kg), licensed under CC BY 4.0.*

## Contact

Write to hello@lightningstudios.ai for corrections, takedown requests, higher limits or a key.
