# Buffett Legacy plugin

This plugin connects Claude to the Buffett Legacy Open Knowledge Graph. It adds one MCP server with 10 read-only tools. The tools help you learn from how Warren Buffett thought: his ideas, lessons, cases, sayings and numbers, each with a pointer to his letters.

## Install

```text
/plugin marketplace add Lightning-Learning-Studios/buffett-legacy-kg
/plugin install buffett-legacy@buffett-legacy
```

## Use

Ask a question in plain words. For example: "What did Buffett learn from buying weak businesses because they were cheap?" Claude calls the tools and points you to the letters.

The plugin needs a free key. Sign in at https://www.lightningstudios.ai/buffett-legacy/open-kg and create one; it works at once. Then set it in your shell before you start Claude:

```bash
export BUFFETT_KG_API_KEY=bk_...
```

Fair-use limits apply to each key.

## Notes

- Labels and summaries are the graph's own words, not Buffett's.
- The gateway serves short public excerpts only, at most 90 words each. Read the rest in the letter.
- Independent, not affiliated with Berkshire Hathaway or Warren Buffett's estate. Not investment advice.
- Privacy: https://buffett-legacy-kg-gateway-production.up.railway.app/privacy. Contact: hello@lightningstudios.ai.
