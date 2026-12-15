#!/usr/bin/env python3
"""
apply_scoring_v2.py — Αντικαθιστά τη score_signal() στο migration_agent_full.py
με το νέο scoring prompt (κριτήρια Κύπρου, v2, 11/12/2026).

  python apply_scoring_v2.py           # ΔΟΚΙΜΗ: δείχνει τι θα αλλάξει, δεν γράφει
  python apply_scoring_v2.py --apply   # backup + αντικατάσταση + έλεγχος σύνταξης

Rollback:  cp migration_agent_full.py.bak_20261211 migration_agent_full.py
"""
import os, sys, shutil, py_compile

os.chdir(os.path.dirname(os.path.abspath(__file__)))
TARGET = "migration_agent_full.py"
BACKUP = "migration_agent_full.py.bak_20261211"

NEW_FUNC = '''def score_signal(title, summary, today=None):
    """Score 1-10: σημασία για μεταναστευτική πίεση προς την Κύπρο (scoring prompt v2, 11/12/2026)"""
    import re as _re
    from datetime import date as _date
    today = today or _date.today().isoformat()
    prompt = f"""You are an intelligence analyst for the Deputy Ministry of Migration and International Protection of the Republic of Cyprus.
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
    try:
        response = gemini_model.generate_content(prompt)
        text = response.text.strip()
    except Exception as e:
        print(f"❌ Error: {e}")
        return 5
    m = _re.search(r"\\b(10|[1-9])\\b", text)
    if not m:
        print(f"  [SCORE-PARSE] μη αναγνώσιμη απάντηση: {text[:40]!r} -> 5")
        return 5
    return int(m.group(1))

'''

s = open(TARGET, encoding="utf-8").read()
assert s.count("def score_signal(") == 1, "score_signal δεν βρέθηκε ακριβώς μία φορά — ΔΕΝ άλλαξε τίποτα"
start = s.index("def score_signal(")
end = s.index("\n# ═", start) + 1          # μέχρι το επόμενο section header (EXPORT & REPORT)
old_func = s[start:end]
if "scoring prompt v2" in old_func:
    print("Το v2 είναι ήδη εφαρμοσμένο. Τίποτα να κάνω.")
    sys.exit(0)
assert "generate_content" in old_func and len(old_func) < 2000, "απρόσμενο περιεχόμενο — ΔΕΝ άλλαξε τίποτα"

print("=== ΣΗΜΕΡΙΝΗ score_signal() ===")
print(old_func)
print(f"=== ΝΕΑ score_signal(): {len(NEW_FUNC.splitlines())} γραμμές (prompt με κριτήρια Κύπρου) ===")

if "--apply" not in sys.argv:
    print("\n(ΔΟΚΙΜΗ) Δεν γράφτηκε τίποτα. Τρέξε με --apply για εφαρμογή.")
    sys.exit(0)

shutil.copy2(TARGET, BACKUP)
new_s = s[:start] + NEW_FUNC + s[end:]
tmp = TARGET + ".new"
open(tmp, "w", encoding="utf-8").write(new_s)
py_compile.compile(tmp, doraise=True)
os.replace(tmp, TARGET)
print(f"\n✅ Εφαρμόστηκε. Backup: {BACKUP}")
print(f"Rollback: cp {BACKUP} {TARGET}")
