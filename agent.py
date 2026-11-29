"""
Partner community content agent.

Reads recent AI / tech news from RSS feeds, asks an LLM to pick what matters
for a B2B partner community of a data & AI services company, and drafts a full
week of WhatsApp posts (digest, question, poll, partner spotlight, insight).

Everything it writes is a DRAFT. A person reviews and edits before posting.

Usage:
    export OPENROUTER_API_KEY=...     # or ANTHROPIC_API_KEY / OPENAI_API_KEY
    python agent.py                   # writes output/weekly_pack_<date>.md
    python agent.py --partner 2       # spotlight a specific partner from partners.json
"""

import argparse
import datetime as dt
import html
import json
import os
import random
import re
import sys
from pathlib import Path

import feedparser

HERE = Path(__file__).parent


# ---------- config ----------

def load_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


# ---------- news ----------

def clean(text: str, limit: int = 400) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return text[:limit]


def fetch_items(feeds, days: int, per_feed: int):
    """Collect recent items from all feeds. Feeds that fail are skipped, not fatal."""
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    items, failed = [], []
    for url in feeds:
        parsed = feedparser.parse(url)
        if parsed.bozo and not parsed.entries:
            failed.append(url)
            continue
        source = clean(parsed.feed.get("title", url), 60)
        count = 0
        for e in parsed.entries:
            ts = e.get("published_parsed") or e.get("updated_parsed")
            if ts:
                published = dt.datetime(*ts[:6], tzinfo=dt.timezone.utc)
                if published < cutoff:
                    continue
            items.append({
                "title": clean(e.get("title", ""), 200),
                "summary": clean(e.get("summary", "")),
                "link": e.get("link", ""),
                "source": source,
            })
            count += 1
            if count >= per_feed:
                break
    return items, failed


# ---------- LLM ----------

def call_llm(system: str, prompt: str, cfg: dict) -> str:
    if os.getenv("OPENROUTER_API_KEY"):
        from openai import OpenAI
        client = OpenAI(base_url="https://openrouter.ai/api/v1",
                        api_key=os.environ["OPENROUTER_API_KEY"])
        resp = client.chat.completions.create(
            model=cfg.get("openrouter_model", "openai/gpt-4o-mini"),
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": prompt}],
        )
        return resp.choices[0].message.content
    if os.getenv("ANTHROPIC_API_KEY"):
        import anthropic
        client = anthropic.Anthropic()
        msg = client.messages.create(
            model=cfg.get("anthropic_model", "claude-sonnet-5"),
            max_tokens=2500,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    if os.getenv("OPENAI_API_KEY"):
        from openai import OpenAI
        client = OpenAI()
        resp = client.chat.completions.create(
            model=cfg.get("openai_model", "gpt-4o-mini"),
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": prompt}],
        )
        return resp.choices[0].message.content
    sys.exit("Set OPENROUTER_API_KEY, ANTHROPIC_API_KEY or OPENAI_API_KEY first.")


def extract_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("Model did not return JSON:\n" + text[:500])
    return json.loads(match.group(0))


SYSTEM = (
    "You are the content assistant for a B2B partner community run on WhatsApp. "
    "Write in clear, friendly, professional English for busy people. Short sentences, "
    "no hype, no buzzwords, no em dashes. Never invent facts: only use the news items given. "
    "Return ONLY valid JSON."
)


def build_prompt(items, cfg, partner):
    news = "\n".join(
        f"[{i}] {it['title']} ({it['source']})\n    {it['summary']}\n    {it['link']}"
        for i, it in enumerate(items)
    )
    partner_txt = json.dumps(partner, ensure_ascii=False) if partner else "none - write a fill-in template"
    return f"""
Community: {cfg['community_description']}
Audience: {cfg['audience']}

This week's news items:
{news}

Partner to spotlight this week: {partner_txt}

Draft the week. Return JSON with exactly these keys:
{{
  "digest": [ {{"item": <index of news item>, "headline": "...", "why_it_matters": "..."}} ],   // exactly 3
  "question": "...",
  "poll": {{"question": "...", "options": ["...", "...", "...", "..."]}},
  "spotlight": "...",
  "insight": "...",
  "event_teaser": "..."
}}

Rules for the digest:
- The readers sell and deliver data and AI projects for business clients. Pick items they can USE:
  new tools, models or platforms they could build with for clients; how companies are adopting AI in practice;
  data infrastructure; AI agents in production; regulation that changes what clients need (for example the EU AI Act).
- Do NOT pick: funding rounds, startup shutdowns, company drama, lawsuits or accusations, executive moves,
  chip supply or geopolitics, consumer gadgets. Skip them even if they are the biggest headlines.
- headline: understandable to someone who has never heard of the company, max 12 words, plain words.
- why_it_matters: one concrete sentence about what a partner could do with this, or what their clients will start asking.
  Never generic ("highlights the importance of", "could impact trust", "emphasizes the need").

Rules for the other posts:
- question: about the partners' real client work, answerable with one concrete example. Ends by inviting a reply.
- poll: about what clients ask for or what partners deliver; four distinct, realistic options that belong to the same category.
- spotlight: 3-4 short lines from the partner data (what they do, best fit for, looking for), ends with how to get in touch.
- insight: one specific, practical observation a partner could use in client work this week, 3-4 short sentences.
  It may build on a digest item. It must say something concrete, not a general lesson.
- event_teaser: one line on a concrete topic for the next members-only session, ends with: Reply \\"in\\" to get the invitation.

Banned everywhere: "stay agile", "navigate the landscape", "in today's fast-paced world", "it's crucial",
"game-changer", "unlock", "leverage", "landscape", "vital for success", exclamation marks.
"""


# ---------- output ----------

def render(pack: dict, items, week_start: dt.date) -> str:
    days = [week_start + dt.timedelta(days=i) for i in range(5)]
    fmt = lambda d: d.strftime("%a %d %b")
    out = [f"# Weekly pack: week of {week_start:%d %B %Y}", "",
           "> Drafts only. Check every fact and link before posting.", ""]

    out += [f"## {fmt(days[0])} · AI & tech digest", "", "*This week in AI, for our partners* 🗞️", ""]
    for n, d in enumerate(pack["digest"], 1):
        link = items[d["item"]]["link"] if 0 <= d.get("item", -1) < len(items) else ""
        out += [f"{n}. *{d['headline']}*", f"   {d['why_it_matters']}", f"   {link}", ""]

    out += [f"## {fmt(days[1])} · Question of the week", "", "*Question of the week* 💬", "", pack["question"], ""]

    poll = pack["poll"]
    out += [f"## {fmt(days[2])} · Poll (create as a WhatsApp poll)", "", f"*Quick poll* 📊 {poll['question']}", ""]
    out += [f"- {o}" for o in poll["options"]] + [""]

    out += [f"## {fmt(days[3])} · Partner spotlight", "", "*Partner spotlight* 🤝", "", pack["spotlight"], ""]

    out += [f"## {fmt(days[4])} · Insight + next event", "", "*Friday insight* 💡", "",
            pack["insight"], "", f"👉 {pack['event_teaser']}", ""]

    out += ["---", "## Review checklist",
            "- [ ] Every digest link opens and says what the post claims",
            "- [ ] Spotlight details confirmed with the partner",
            "- [ ] Event date and topic agreed with the team",
            "- [ ] Tone checked: helpful, not salesy", ""]
    return "\n".join(out)


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "config.json"))
    ap.add_argument("--partners", default=str(HERE / "partners.json"))
    ap.add_argument("--partner", type=int, help="index of partner to spotlight")
    ap.add_argument("--out", default=str(HERE / "output"))
    args = ap.parse_args()

    cfg = load_json(Path(args.config))
    partners = load_json(Path(args.partners), default=[]) or load_json(HERE / "partners.example.json", default=[])

    items, failed = fetch_items(cfg["feeds"], cfg.get("days", 7), cfg.get("items_per_feed", 8))
    if failed:
        print(f"Skipped {len(failed)} feed(s) that could not be read.")
    if len(items) < 3:
        sys.exit("Not enough recent news items to build a digest.")
    print(f"Collected {len(items)} news items.")

    partner = None
    if partners:
        partner = partners[args.partner] if args.partner is not None else random.choice(partners)

    pack = extract_json(call_llm(SYSTEM, build_prompt(items, cfg, partner), cfg))

    today = dt.date.today()
    week_start = today + dt.timedelta(days=(7 - today.weekday()) % 7 or 7)  # next Monday
    Path(args.out).mkdir(exist_ok=True)
    path = Path(args.out) / f"weekly_pack_{week_start:%Y-%m-%d}.md"
    path.write_text(render(pack, items, week_start), encoding="utf-8")
    print(f"Saved draft: {path}")


if __name__ == "__main__":
    main()
