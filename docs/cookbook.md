# Cookbook: 10 questions about how Buffett thought

Each recipe asks one question that a reader might bring. It shows the tool calls, what came back from release 1.0.0, and how to turn the answer into something useful.

The results below are labels and pointers from the graph. Labels are our own words, not Buffett's. To read what he wrote, open the pointer's `source_url` and find the section and paragraph.

None of this is investment advice. The letters describe past events and his views at the time.

## 1. Why should a stock's result follow its business?

```json
{"tool": "search_ideas", "arguments": {"query": "why stock results follow the business over the long run", "limit": 5}}
```

The top results tie a stock's long-run result to the business underneath it. Examples: the lesson "Stock prices track underlying business value measures over long periods", the 1999 claim "Stock performance must match business performance over time", and the tension "Business performance vs. stock price performance".

**Next step.** Call `get_item` on the tension. Its `neighbours` show the ideas on each side and the cases behind them. Its `evidence` points to the paragraphs in the letters.

**What to learn.** He judged an investment by the business, not by the stock price. Ask a reader to name one business they would hold for 10 years, and why.

## 2. How did his view of share repurchases change?

```json
{"tool": "trace_idea", "arguments": {"topic": "share repurchases"}}
```

The graph finds the idea "Share repurchases by investees" with 5 steps, from 1980 to 2018. The 1986 step has the label `repeated`. Three steps have no label, so the graph does not claim a change there.

The `changes` list adds claims joined by change links. For example, a 2016 claim about Berkshire's repurchase threshold has `qualified` links to earlier items about repurchases.

**Next step.** Call `find_where_he_wrote` with `year_from` and `year_to` set to the earliest and the latest year. Read both passages before you describe a change.

**What to learn.** A view that lasts 40 years still gains conditions. Ask a reader which condition he added, and why.

## 3. What did he learn from buying weak businesses cheaply?

```json
{"tool": "cases_and_lessons", "arguments": {"query": "buying a mediocre business because it was cheap", "limit": 4}}
```

The results include:

- the lesson "Prefer partial interest in a wonderful business over 100% of a mediocre one", with cases such as the Capital Cities Communications minority investment;
- the case "Mistake of buying control of Berkshire Hathaway in 1965", linked to the lessons "Bargain-purchase folly" and "cigar-butt investing";
- the lesson "Favoring sound firms over cheap turnarounds", with the case "Waumbec Mills acquisition".

**Next step.** Call `get_item` on the first lesson. It has `EXEMPLIFIES` cases, `GROUNDS` claims and `EXPRESSES` sayings, each with a pointer.

**What to learn.** His own mistakes taught the lesson. Ask a reader where they paid too little for something that cost them more later.

## 4. How did he judge managers?

```json
{"tool": "search_ideas", "arguments": {"query": "how to judge and choose managers", "types": ["Teaching", "Practice"], "limit": 5}}
```

The results include "evaluating managers on underlying capital" (1987), "Selecting managers with an owner mindset" and "Loyalty to faithful operating managers during divestiture" (1979).

**Next step.** Call `get_item` on each lesson and compare the cases linked to them.

**What to learn.** He measured a manager by the return on the capital that the manager controls. Ask a reader how their own team is measured.

## 5. Where did he explain the cost of insurance float?

```json
{"tool": "find_where_he_wrote", "arguments": {"query": "the cost of insurance float", "limit": 4}}
```

The gateway points to 4 places, all in the 1990s. Examples: the 1992 letter, section "Insurance Operations", paragraph 49, and the 1998 letter, section "The Economics of Property-Casualty Insurance", paragraph 62.

None of these 4 passages has a public excerpt, so the answer holds pointers only. Open each `source_url` to read the passage.

**What to learn.** He explained float more than once, in more than one way. Ask a reader to explain float in one sentence after reading 2 of the passages.

## 6. Where does the Noah saying come from?

```json
{"tool": "find_sayings", "arguments": {"query": "Noah ark predicting rain", "limit": 3}}
```

The graph has 2 sayings on this subject, "The Noah Principle" and "Noah's Law". Both name Warren E. Buffett as the speaker. The first appears in the 1981 and 2001 letters. The second appears in the 2015 letter, in the section "Important Risks". The answer holds `wording: null`. Read the words in the letter.

**What to learn.** He reused one image over 30 years. Ask a reader what the image warns against, in their own words.

## 7. What did GEICO mean to Berkshire?

```json
{"tool": "people_and_companies", "arguments": {"name": "GEICO", "limit": 8}}
```

The `related` list, by year:

- 1977: Berkshire holds a stake in GEICO.
- 1980: GEICO has a low-cost advantage and uses direct auto underwriting. The case "GEICO 1976 Resuscitation by General Re" appears. John J. Byrne holds a role there.
- 1982: Louis A. Simpson holds a role there.

`numbers_available` lists underwriting results and float from 1996 to 2016, and cost and market value from 1977 to 1995.

**Next step.** Call `company_numbers` with `company: "GEICO"` and `metric: "float"`.

**What to learn.** He held a stake for almost 20 years before he owned the whole company. Ask a reader what he saw first.

## 8. How did Berkshire's float grow in the 1990s?

```json
{"tool": "company_numbers", "arguments": {"company": "Berkshire Hathaway", "metric": "insurance float", "year_from": 1990, "year_to": 2000}}
```

Each value names the letter that first printed it. The tool leaves out 65 reprints in later letters. Some periods have 2 values on 2 bases. For example, 1990 has a yearly average in millions and a rounded total in billions. The `basis` field tells them apart.

**What to learn.** Float grew many times over in the decade, and the largest step came in 1998. Ask a reader to find the cause in the letter that reports the 1998 figure.

## 9. What are the big themes of his thinking?

```json
{"tool": "list_themes", "arguments": {}}
```

The top themes include "Operating Franchises and Business Models", "Economic Reality Versus Accounting Numbers", "Capital Allocation and Managerial Stewardship" and "Investing as Business Ownership". Each theme has principles under it.

**Next step.** Call `list_themes` with one theme id. Each principle comes with up to 3 example items.

**What to learn.** The themes give a reading plan. A reader can take one theme a week.

## 10. How did he talk about his own mistakes?

```json
{"tool": "search_ideas", "arguments": {"query": "admitting mistakes openly to shareholders", "limit": 5}}
```

The results include the theme "Candid Review of Investment Mistakes" (from 1989), the lesson "Taking personal responsibility for capital allocation mistakes" (1999) and a 2024 claim about the corporate taboo on admitting mistakes.

**Next step.** Call `get_item` on the theme. Its `evidence` points to the letters where he reviewed his errors, and its `neighbours` show the linked cases and lessons.

**What to learn.** He wrote about his mistakes for 35 years. Ask a reader what changes when a leader names an error in public.
