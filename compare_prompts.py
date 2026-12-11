#!/usr/bin/env python3
"""
compare_prompts.py — ΔΟΚΙΜΗ: παλιό vs νέο scoring prompt (RSS), ΧΩΡΙΣ εγγραφή στη βάση.

Τρέχει το ίδιο μοντέλο που χρησιμοποιεί το σύστημα σε:
  A) τα πρόσφατα RSS σήματα (από 2/12, μετά την αλλαγή μοντέλου)
  B) τα σήματα που έχουν ανθρώπινη αξιολόγηση (ratings)
και δείχνει δίπλα-δίπλα τις βαθμολογίες, πόσα θα γίνονταν alerts (>=8),
και πόσο συμφωνεί κάθε prompt με τις ανθρώπινες αξιολογήσεις.

Χρήση (στο project dir, με .venv):
  nohup python -u compare_prompts.py > compare.log 2>&1 &
  tail -f compare.log
"""
import os, re, sqlite3, sys, time

os.chdir(os.path.dirname(os.path.abspath(__file__)))
for l in open(".env", encoding="utf-8"):
    if "=" in l and not l.startswith("#"):
        k, v = l.strip().split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

import google.generativeai as genai
genai.configure(api_key=os.environ["GEMINI_API_KEY"])
MODEL = os.environ.get("GEMINI_MODEL", "models/gemini-2.5-flash")
model = genai.GenerativeModel(MODEL)
from datetime import date as _date
TODAY = _date.today().strftime("%d %B %Y")

# ── Παλιό prompt (όπως είναι σήμερα στο migration_agent_full.py) ─────────────
def prompt_old(title, summary):
    return f"""
        Rate this migration-related signal from 1-10:
        Title: {title}
        Summary: {summary}

        Scoring: 1-3 (low impact), 4-6 (medium), 7-10 (high impact)
        Reply with ONLY a number.
        """

# ── Νέο prompt: ρητά κριτήρια Κύπρου ─────────────────────────────────────────
def prompt_new(title, summary, today=None):
    today = today or TODAY
    return f"""You are an intelligence analyst for the Deputy Ministry of Migration and International Protection of the Republic of Cyprus.
Score how important this news item is for anticipating irregular migration pressure on the Republic of Cyprus in the coming days or weeks.

Main routes to Cyprus: boats from Lebanon (Tripoli, Akkar) and the Syrian coast (Tartus, Latakia, Arwad); from Turkey to the areas of Cyprus not under government control and then across the Green Line (the main route today); smaller flows from Turkey's southern coast (Mersin, Tasucu, Anamur), Egypt and eastern Libya.

Scale:
9-10  Direct, concrete event involving Cyprus or its routes: boat departures, interceptions, arrivals or shipwrecks linked to Cyprus; smuggling networks targeting Cyprus; large Green Line crossings; mass evacuation orders or sudden displacement of large populations in Lebanon or on the Syrian coast; a decision that directly changes the Cyprus route (Cyprus/EU agreements with Lebanon or Syria, border or asylum measures by Cyprus).
7-8   Strong driver in a source or transit country: large-scale displacement in Lebanon or Syria; opening or closing of Syria-Lebanon or Turkey-Syria border crossings; EU or Cyprus asylum policy changes affecting Syrians; large-scale deportations or forced returns of Syrians from Lebanon or Turkey; migrant boat departures or interceptions elsewhere in the Eastern Mediterranean (Lebanon, Syria, Turkey's southern coast, eastern Libya, Egypt); student-visa or air-route patterns into the north of Cyprus.
5-6   Relevant context: security incidents or military strikes in Lebanon or Syria without reported displacement; humanitarian conditions; UNHCR/IOM figures on refugees or returns; economic shocks that plausibly push emigration.
3-4   General regional politics or conflict with no link to population movement.
1-2   Unrelated: business, culture, sports, domestic politics, individual court or human-rights cases unrelated to migration, or a mere mention of Cyprus without migration content.

Rules:
- Today is {today}. Score only NEW developments. Anniversaries, commemorations, retrospectives, timelines of past events and historical background score 1-4, however dramatic the events they describe (example: posts marking the anniversary of the fall of the Assad regime in December 2024 are retrospective, not new events).
- Ignore labels or tags in the text such as [BORDER INFO] or [MACRO INFO]; judge only the content.
- Decisions by the EU or the EU Agency for Asylum (EUAA) on asylum for Syrians, or on returns to Syria, score at least 8: Cyprus applies them directly.
- Use the full scale. Do not default to the middle. Judge relevance to Cyprus, not general newsworthiness.

Title: {title}
Summary: {summary}

Reply with ONLY the integer score (1-10)."""

def parse(text):
    m = re.search(r"\b(10|[1-9])\b", text or "")
    return int(m.group(1)) if m else None

def score(prompt):
    for attempt in range(3):
        try:
            raw = model.generate_content(prompt).text.strip()
            return parse(raw), raw.replace("\n", " ")[:20]
        except Exception as e:
            err = str(e)[:60]
            time.sleep(2 + attempt * 3)
    return None, "ERR " + err

def spearman(a, b):
    def ranks(x):
        order = sorted(range(len(x)), key=lambda i: x[i])
        r = [0.0] * len(x); i = 0
        while i < len(x):
            j = i
            while j + 1 < len(x) and x[order[j + 1]] == x[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return r
    if len(a) < 5:
        return None
    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** 0.5
    return num / den if den else None

# Μόνο ανάγνωση: η βάση ανοίγει read-only
db = sqlite3.connect("file:migration_data.db?mode=ro", uri=True)

recent = db.execute("""
    SELECT id, date, score, title, summary, substr(source,1,16)
    FROM signals WHERE date >= '2026-12-02' AND source NOT LIKE 'TG:%'
    ORDER BY id DESC LIMIT 40""").fetchall()

rated = db.execute("""
    SELECT s.id, s.date, s.score, s.title, s.summary, substr(s.source,1,16), AVG(r.rating)
    FROM ratings r JOIN signals s ON s.id = r.signal_id
    WHERE s.source NOT LIKE 'TG:%'
    GROUP BY s.id ORDER BY s.id DESC""").fetchall()

print(f"Μοντέλο: {MODEL}")
print(f"A) Πρόσφατα RSS (από 2/12): {len(recent)}   B) Με ανθρώπινη αξιολόγηση: {len(rated)}\n")

def run(rows, label, with_human=False):
    print(f"===== {label} =====")
    print(f"{'id':>5} {'ημ/νία':10} {'DB':>2} {'ΠΑΛΙΟ':>5} {'ΝΕΟ':>4}" + (" ΑΝΘΡ" if with_human else "") + "  πηγή             | τίτλος")
    olds, news, hums = [], [], []
    for row in rows:
        sid, d, db_sc, title, summ, src = row[:6]
        o, _ = score(prompt_old(title, summ))
        n, raw_n = score(prompt_new(title, summ, today=d))
        h = row[6] if with_human else None
        flag = "  <-- ALERT" if (n or 0) >= 8 else ""
        hum_txt = f" {h:4.1f}" if with_human else ""
        print(f"{sid:>5} {d:10} {db_sc:>2} {str(o):>5} {str(n):>4}{hum_txt}  {src:16} | {(title or '')[:70]}{flag}")
        if n is None:
            print(f"        [νέο prompt: μη αναγνώσιμη απάντηση: {raw_n!r}]")
        if o is not None and n is not None:
            olds.append(o); news.append(n)
            if with_human: hums.append(h)
        time.sleep(0.3)
    if olds:
        print(f"\n  Μέσος όρος: παλιό {sum(olds)/len(olds):.1f} | νέο {sum(news)/len(news):.1f}")
        print(f"  Alerts (>=8): παλιό {sum(x>=8 for x in olds)} | νέο {sum(x>=8 for x in news)}  (σε {len(olds)} ειδήσεις)")
        print(f"  Score 7:      παλιό {sum(x==7 for x in olds)} | νέο {sum(x==7 for x in news)}")
        if with_human:
            so, sn = spearman(olds, hums), spearman(news, hums)
            fmt = lambda v: f"{v:.2f}" if v is not None else "—"
            print(f"  Συμφωνία με ανθρώπινη αξιολόγηση (Spearman): παλιό {fmt(so)} | νέο {fmt(sn)}   (1 = τέλεια, 0 = καμία)")
    print()

if len(sys.argv) > 1 and sys.argv[1] == "relevant":
    # Δοκιμή 2: μόνο ειδήσεις με σχετικό περιεχόμενο, RSS ΚΑΙ Telegram, από 15/11
    terms = ["κύπρ", "cyprus", "βάρκ", "σκάφ", "boat", "μετανάστ", "migrant", "πρόσφυγ", "refugee",
             "εκκέν", "evacuat", "άσυλ", "asylum", "απέλασ", "deport", "εκτοπ", "displac",
             "διακιν", "smuggl", "λιμενικ", "coast guard", "πράσινη γραμμή", "green line", "σύνορ", "border"]
    # Το lower() της SQLite δεν αλλάζει ελληνικά κεφαλαία: προσθέτουμε και την κεφαλαία μορφή
    terms += [t[0].upper() + t[1:] for t in terms if not t.isascii()]
    cond = " OR ".join(["lower(coalesce(title,'') || ' ' || coalesce(summary,'')) LIKE ?"] * len(terms))
    relevant = db.execute(f"""
        SELECT id, date, score, title, summary, substr(source,1,16)
        FROM signals WHERE date >= '2026-11-15' AND ({cond})
        ORDER BY id DESC LIMIT 40""", [f"%{t}%" for t in terms]).fetchall()
    print(f"Δοκιμή 2 — σχετικές ειδήσεις (RSS + Telegram) από 15/11: {len(relevant)}")
    print("Στήλη DB: πριν την 1/12 = παλιό μοντέλο· TG = δικό του prompt.\n")
    run(relevant, "Γ) ΣΧΕΤΙΚΕΣ ΕΙΔΗΣΕΙΣ — RSS + TELEGRAM")
else:
    run(recent, "A) ΠΡΟΣΦΑΤΑ RSS ΣΗΜΑΤΑ (μετά την αλλαγή μοντέλου)")
    run(rated, "B) ΣΗΜΑΤΑ ΜΕ ΑΝΘΡΩΠΙΝΗ ΑΞΙΟΛΟΓΗΣΗ", with_human=True)
print("ΤΕΛΟΣ — δεν γράφτηκε τίποτα στη βάση.")
