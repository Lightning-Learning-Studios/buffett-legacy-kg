# Quickstart

## 1. The endpoint

```text
https://buffett-legacy-kg-gateway-production.up.railway.app/mcp
```

The gateway speaks MCP over streamable HTTP. It is stateless, so a client does not need to open a session first. An agent can read the public discovery document at `/.well-known/mcp` before it connects.

## 2. A key, or no key

- **With a key.** Sign in at https://www.lightningstudios.ai/buffett-legacy/open-kg and create one. It is free and works at once. Send it in the `x-api-key` header, or as `Authorization: Bearer <key>`. A key starts with `bk_`.
- **Without a key.** When the sign-in-free mode is on, you can call the gateway with no key. The limits are tighter. The discovery document says whether the mode is on (`mcp.authentication.sign_in_free`).

A wrong key is always refused, even when the sign-in-free mode is on.

## 3. Connect a client

**Claude Code**, with the plugin:

```bash
/plugin marketplace add Lightning-Learning-Studios/buffett-legacy-kg
/plugin install buffett-legacy@buffett-legacy
```

The plugin reads your key from `BUFFETT_KG_API_KEY`.

**Claude Code**, by hand, with a key:

```bash
claude mcp add --transport http buffett-legacy https://buffett-legacy-kg-gateway-production.up.railway.app/mcp \
  --header "x-api-key: $BUFFETT_KG_KEY"
```

**Claude Desktop and claude.ai.** Add a custom connector with the endpoint above.

**ChatGPT.** In developer mode, add a connector with the endpoint above.

**Any other MCP client.** Use the streamable HTTP transport and the endpoint above.

## 4. Try it with curl

```bash
curl -s https://buffett-legacy-kg-gateway-production.up.railway.app/mcp \
  -H "x-api-key: $BUFFETT_KG_KEY" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_ideas","arguments":{"query":"how to judge a manager","limit":3}}}'
```

## 5. Ask a first question

Ask your assistant something like this:

> Using the Buffett Legacy tools, what did Buffett learn from buying weak businesses because they were cheap? Point me to the letters.

The assistant will call `cases_and_lessons`, open the best lesson with `get_item`, and give you pointers to the letters. [cookbook.md](cookbook.md) has 9 more questions.

## Run the gateway on your own computer

```bash
pip install -e '.[dev]'
cp .env.example .env    # fill in NEO4J_URI, NEO4J_USER and NEO4J_PASSWORD
set -a; . ./.env; set +a
MCP_TRANSPORT=http PORT=8000 python -m gateway.server
```

Then use `http://127.0.0.1:8000/mcp` as the endpoint. Set `GATEWAY_API_KEYS` to a key of your choice, or set `GATEWAY_REQUIRE_API_KEY=false` for a test on your own computer.
