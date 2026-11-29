# Partner community content agent

A small agent that drafts a full week of posts for a B2B partner community on WhatsApp.

Every week it:

1. reads recent AI and tech news from a few RSS feeds,
2. asks an LLM to pick the items that matter to people who sell and deliver data and AI projects,
3. drafts the week in a fixed rhythm:
   - **Monday:** AI and tech digest, three items with one line each on why they matter
   - **Tuesday:** question of the week
   - **Wednesday:** poll
   - **Thursday:** partner spotlight, filled from a partner profile
   - **Friday:** practical insight plus a teaser for the next members-only session
4. saves it as a Markdown file with a review checklist.

**Everything it produces is a draft.** A person checks every fact and link and edits the tone before anything is posted. The agent never posts on its own.

## Run it

```bash
pip install -r requirements.txt
export OPENROUTER_API_KEY=...       # or ANTHROPIC_API_KEY / OPENAI_API_KEY
python agent.py                     # random partner for the spotlight
python agent.py --partner 0         # a specific partner
```

The draft is saved to `output/weekly_pack_<next Monday>.md`.

## Customise

- `config.json`: community description, audience, RSS feeds, model names
- `partners.json`: real partner profiles for spotlights (copy the structure from `partners.example.json`; the examples are fictional). Kept out of version control.

## Design choices

- **Only uses news it was given.** The model is told not to invent facts, and every digest item keeps its source link so it can be checked.
- **Feeds that fail are skipped,** not fatal, so one broken feed does not stop the week.
- **Human in the loop by design.** Drafting is the slow part of running a community; judgement about what to post stays with a person.
