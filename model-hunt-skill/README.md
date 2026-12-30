# model-hunt-skill

Finds free 3D models for one Printly customer request. The Printly runner on Macserver starts it for every search in the Quotes tab.

- **Everything merged to `main` is live from the next search.** Try changes on a branch first.
- Keep the folder name, `SKILL.md` and `name: model-hunt-skill` as they are. The runner looks for exactly these.
- The reply format is shared with the app. Never change it here alone.
- Commands inside `SKILL.md` don't run, and the skill can only search the web, open pages and report progress.

## Common changes

| To change | Where in SKILL.md |
|---|---|
| Sites | Site list. First check that the site's terms allow it and that its pages show grams and print time |
| What throws a model out | Must-haves and Red flags |
| What happens with too few good models | Fill up to 10 |
| The printer | Printly's printer |
| What counts more | The score |
| Length and mix of the list, split between sites | Step 6 |
| Glue, budget, size, colours | Step 5. The ₹ numbers match `rate-analyser` |
| What the label says | The note |

## Sites checked on 24 December 2026

| Site | Result |
|---|---|
| Printables | Search results only. Opening its pages is refused (HTTP 403). Its terms forbid scraping, so searches stay small. The official Prusa connector is the next step |
| MakerWorld | Search results only. The skill never opens the site, because its Terms of Use, section 9, forbid access by robots and AI services without written permission. The wording is broad, so written permission is still worth asking for |
| MakerOnline (Anycubic) | Not used. Terms, section 15.1, forbid crawlers, scripts and AI tools without written permission |
| Creality Cloud, Nexprint | Not used yet. Terms not fully checked |
| Thingiverse, Cults3D | Not used. Usually no grams or print time |

## Where popular MakerWorld models are found

Tried on 24 December 2026.

| Place | Works? |
|---|---|
| MakerWorld search results | Yes. Grams, hours, rating and downloads for models with one print profile |
| MakerWorld topic pages (`/more-models/`) and collections, in search results | Yes, for names. Numbers can sit next to the wrong model |
| 3dsearch.net | Yes. Labelled downloads and links to MakerWorld. Its terms forbid only mass retrieval that disturbs the site |
| Articles, such as abduzeedo.com, SlashGear, 3druck.com, All3DP | Yes. Often with direct links |
| Bambu Lab forum, YouTube, Pinterest, TikTok | Yes, in search results |
| Instagram, X, Facebook | Nothing came back |
| Reddit | No. The search tool refuses it |

## Measured on 24 December 2026

- In Claude Code, WebSearch returns a summary written by a small model, not the page text. The findings below came from another search tool that shows raw text, so they don't fully apply on Macserver.
- On Macserver, version 2.2.0 saw 137 models, but the summaries described only about 33, and 9 had grams and time. Sonnet and Opus 5.5 both stopped within 46 to 91 seconds.

- Searches for broad products (planter, vase, coaster set, desk organizer, fruit bowl) gave 1 to 5 models each with 100 or more ratings. Key holders, candle holders and lamps gave none with grams.
- Popular models often have several print profiles, and results then show no grams. The designer's description sometimes does.
- Creality Cloud was tested as third site. It shows grams and time, but not how many people rated, so nothing can pass. Its terms were not found. Nexprint shows ratings from hardly anyone.
- Comments of other people do appear in search results, but mostly in results without grams. A second search for the grams of a loved model failed each time it was tried. Adding "cute" and "gift" to the search finds charming models that do show grams.
- Two numbers before "Boost" are likes and saves. Checked with one model, whose likes and downloads matched other pages. Models that are saved far more often than downloaded are the ones people want.

## Measured on 25 December 2026

- Models with one print profile show grams, but seldom have 100 raters. Key holders: 8 to 42 people. The popular ones have several profiles, 100 to 254 people on one profile, and show no grams.
- Grams per print hour of 30 known models: median 35, from 15 to 62. With 30 g per hour, 26 of 30 were within 50% of the real weight. The worst was double.
- MakerWorld topic pages (`/more-models/`) list popular names. Searching a name with its designer finds the model page.

## Measured on 30 December 2026

- Opening a MakerWorld page is refused: HTTP 403 with a bot check, also for WebFetch. Its terms, section 9, forbid crawlers, scrapers and AI services, so don't work around it. No public API was found. The Wayback Machine had 1 of 5 pages.
- Named characters have few raters. For Crayon Shin-chan, the most rated model had 24, so version 3.0.0 returned nothing, twice.
- Look-up wording, the same 10 models each time. One search per model found the page of 9 with the long order and of 8 with the short question, but for one model only the short question gave the print times. Two titles in one search lost about half of the models. So the short question, with the exact title in quotes, is the retry.
- Pages with several print profiles show no grams in search results, whatever the wording.
- "Extended" searches found no more than standard ones.
- Prusa has an official connector for Printables (https://mcp.prusa3d.com/mcp, beta, sign-in with a Prusa account). Not tested. Its terms don't say whether business use is allowed.
