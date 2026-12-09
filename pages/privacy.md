<!-- DRAFT. A person at Lightning Studios must review this legal text before it is published. Items marked "to confirm" are not final. -->

# Privacy policy: Buffett Legacy Open Knowledge Graph

Last updated: December 4, 2026 (draft)

The Buffett Legacy Open Knowledge Graph is a free study tool from Lightning Studios. An assistant such as Claude or ChatGPT, or your own program, can use it to look up the ideas in Warren Buffett's shareholder letters. This page says what our server receives and what it keeps.

## The short version

- The server stores no questions and no answers.
- The server holds no account for you. A key, if you use one, is the only thing that identifies you.
- We do not sell data, and we show no advertisements.

## What the server receives

Each request to the server contains:

- the search words or the item id that your assistant or program chose;
- your network address (IP address), which every internet request carries;
- your API key, if you send one.

We do not receive your name or the rest of your conversation.

## What the server keeps

| What we keep | Why | How long |
| --- | --- | --- |
| One log line per request: the time, the tool name, the result code and the response time | To find and repair faults | 30 days (to confirm) |
| An id for your key, or a one-way hash of your network address | To apply fair-use limits | The hash uses a random value that changes on every restart. We cannot turn it back into an address. |
| For a key: the email address and the project name you gave us, and when the key was last used | To manage keys | Until you ask us to delete the key (to confirm) |

The server never writes your search words, your item ids or the answers to a log or a database.

## Who else processes data

| Company | What it receives | Why |
| --- | --- | --- |
| DeepInfra | The search words only, with no address and no identity | It turns the words into numbers that the search uses |
| Railway | All requests, as our hosting company | It runs the server and the graph database |
| Supabase | Your key, when the server checks it | It holds the key table |
| Anthropic, OpenAI or another assistant company | Your conversation, under its own privacy policy | It runs the assistant you use |

## Links

Answers hold links to the letters on Berkshire Hathaway's website. If you open a link, that website's privacy policy applies.

## Children

The service is for people aged 13 and over. We do not knowingly collect personal data from anyone younger.

## Your choices

To stop all processing, stop using the service or remove the plugin from your assistant. To delete your key and its email address, write to us.

## Contact

Lightning Studios, hello@lightningstudios.ai
