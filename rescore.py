#!/usr/bin/env python3
"""
rescore.py — Επαναβαθμολόγηση σημάτων που αποθηκεύτηκαν με fallback (score=5,
χωρίς enrichment) κατά τη διακοπή του Gemini API (402 RESOURCE_EXHAUSTED).

Χρησιμοποιεί ΤΙΣ ΙΔΙΕΣ συναρτήσεις του συστήματος:
  - score_signal()      από migration_agent_full.py
  - extract_entities()  από entity_extractor.py

Χρήση (μέσα στο project dir, με ενεργό .venv):
  python rescore.py                      # dry-run: δείχνει τι θα άλλαζε, δεν γράφει
  python rescore.py --apply              # εφαρμόζει τις αλλαγές
  python rescore.py --from 2026-10-27 --to 2026-10-30 --apply
"""
import argparse, json, os, sqlite3, sys, time, shutil
from datetime import datetime

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

ap = argparse.ArgumentParser()
ap.add_argument("--from", dest="d_from", default="2026-10-27")
ap.add_argument("--to", dest="d_to", default="2026-10-30")
ap.add_argument("--apply", action="store_true", help="γράψε στη βάση (αλλιώς dry-run)")
ap.add_argument("--all", action="store_true", help="όλα τα σήματα του διαστήματος, όχι μόνο τα score=5")
args = ap.parse_args()

DB = "migration_data.db"

# ── Φόρτωση .env (όπως το σύστημα) ───────────────────────────────────────────
if os.path.exists(".env"):
    for line in open(".env", encoding="utf-8"):
        if "=" in line and not line.startswith("#"):
            k, v = line.strip().split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

# ── Εισαγωγή των συναρτήσεων του συστήματος ─────────────────────────────────
print("Φόρτωση συναρτήσεων συστήματος (score_signal, extract_entities)...")
from migration_agent_full import score_signal          # noqa: E402
from entity_extractor import extract_entities          # noqa: E402

# ── Έλεγχος ότι το API απαντά πριν αγγίξουμε οτιδήποτε ──────────────────────
probe = score_signal("Test", "Coast guard intercepts boat with 40 migrants off Lebanon")
if probe == 5:
    # Το 5 είναι ΚΑΙ το fallback — δεύτερη δοκιμή με προφανώς χαμηλό σήμα
    probe2 = score_signal("Test", "Local bakery opens second branch in Beirut")
    if probe2 == 5:
        print("❌ Το Gemini μάλλον ΔΕΝ απαντά (δύο δοκιμές επέστρεψαν 5 = fallback). Έλεγξε credits. Διακοπή.")
        sys.exit(1)
print(f"✅ Gemini απαντά (probe score={probe})")

# ── Επιλογή σημάτων ──────────────────────────────────────────────────────────
conn = sqlite3.connect(DB)
cur = conn.cursor()
where = "date BETWEEN ? AND ?"
params = [args.d_from, args.d_to]
if not args.all:
    where += " AND score = 5"
cur.execute(f"SELECT id, date, source, title, summary, score, country, category FROM signals WHERE {where} ORDER BY id", params)
rows = cur.fetchall()
print(f"Σήματα προς επαναβαθμολόγηση: {len(rows)} ({args.d_from} → {args.d_to}{'' if args.all else ', μόνο score=5'})")
if not rows:
    sys.exit(0)

# ── Backup πριν από εγγραφή ──────────────────────────────────────────────────
if args.apply:
    bak = f"migration_data.db.bak_rescore_{datetime.now():%Y%m%d_%H%M%S}"
    shutil.copy2(DB, bak)
    print(f"💾 Backup: {bak}")

changed = 0
summary_counts = {"up": 0, "down": 0, "same": 0}
for sid, d, src, title, summ, old_score, old_country, old_cat in rows:
    # Το summary μπορεί να είναι ήδη ελληνικό (αν το enrichment είχε πετύχει) ή ο αγγλικός τίτλος
    new_score = score_signal(title, summ or title)
    ent = extract_entities(title, summ or title) or {}
    new_country = ent.get("primary_country") or old_country or ""
    new_cat = ent.get("category") or old_cat or "Other"
    summary_el = (ent.get("summary_el") or "").strip()

    arrow = "↑" if new_score > old_score else "↓" if new_score < old_score else "="
    summary_counts["up" if arrow == "↑" else "down" if arrow == "↓" else "same"] += 1
    print(f"  [{sid}] {d} {src[:22]:22} {old_score}→{new_score} {arrow}  {old_cat or '-'}→{new_cat}  {new_country or '-'}  | {title[:60]}")

    if args.apply:
        cur.execute("""
            UPDATE signals SET
                score = ?,
                country = ?,
                countries = ?, people = ?, organizations = ?, locations = ?,
                category = ?, confidence = ?,
                summary = CASE WHEN ? != '' THEN ? ELSE summary END
            WHERE id = ?
        """, (
            new_score, new_country,
            json.dumps(ent.get("countries", []), ensure_ascii=False),
            json.dumps(ent.get("people", []), ensure_ascii=False),
            json.dumps(ent.get("organizations", []), ensure_ascii=False),
            json.dumps(ent.get("locations", []), ensure_ascii=False),
            new_cat, ent.get("confidence", 0.0),
            summary_el, summary_el,
            sid,
        ))
        changed += 1
        if changed % 10 == 0:
            conn.commit()
    time.sleep(0.4)  # ήπιος ρυθμός προς το API

if args.apply:
    conn.commit()
    print(f"\n✅ Ενημερώθηκαν {changed} σήματα. ↑{summary_counts['up']} ↓{summary_counts['down']} ={summary_counts['same']}")
    cur.execute("SELECT date, count(*), sum(score>=8), round(avg(score),1) FROM signals WHERE date BETWEEN ? AND ? GROUP BY date ORDER BY date", [args.d_from, args.d_to])
    print("Νέα εικόνα ανά ημέρα (count, alerts≥8, avg):")
    for r in cur.fetchall():
        print("  ", r)
else:
    print(f"\n(dry-run) Θα άλλαζαν {len(rows)} σήματα: ↑{summary_counts['up']} ↓{summary_counts['down']} ={summary_counts['same']}. Τρέξε με --apply για εφαρμογή.")
conn.close()
