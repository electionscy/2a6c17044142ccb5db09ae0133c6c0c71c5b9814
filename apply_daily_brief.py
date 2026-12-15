#!/usr/bin/env python3
"""
apply_daily_brief.py — Το email «Migration Alert» φεύγει ΚΑΘΕ βράδυ.

  • Ημέρα με ειδήσεις score ≥ 8: ακριβώς όπως πριν.
  • Ημέρα χωρίς ειδήσεις score ≥ 8: ίδια δομή email με τις 5 σημαντικότερες
    ειδήσεις της ημέρας και σαφή σημείωση ότι δεν υπήρξαν ειδοποιήσεις υψηλής
    προτεραιότητας. Θέμα: «[Migration Alert] Κορυφαίες εξελίξεις ημέρας — ηη/μμ/εεεε».

Αλλάζει ΜΟΝΟ τη check_high_alerts() στο email_alerts.py.

  python apply_daily_brief.py           # ΔΟΚΙΜΗ: δεν γράφει τίποτα
  python apply_daily_brief.py --apply   # backup + αντικατάσταση + έλεγχος σύνταξης

Rollback:  cp email_alerts.py.bak_20261215 email_alerts.py
"""
import os, sys, shutil, py_compile

os.chdir(os.path.dirname(os.path.abspath(__file__)))
TARGET = "email_alerts.py"
BACKUP = "email_alerts.py.bak_20261215"

NEW_FUNC = '''def check_high_alerts(day=None):
    """Alert email κάθε βράδυ (v2, 15/12/2026).
    Με ειδήσεις score ≥ 8 → alert όπως πριν. Χωρίς → οι 5 σημαντικότερες εξελίξεις της ημέρας."""
    BRIEF_TOP_N = 5
    sent = load_sent_log()
    already_sent = set(sent.get("alert_ids", []))
    brief_dates = set(sent.get("brief_dates", []))

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    today = day or now_cy().strftime("%Y-%m-%d")
    cursor.execute("""
        SELECT rowid, source, score, summary, link, country, category, date
        FROM signals
        WHERE score >= ? AND date = ?
        ORDER BY score DESC
    """, (ALERT_THRESHOLD, today))
    rows = cursor.fetchall()

    new_alerts = [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7])
                  for r in rows if r[0] not in already_sent]

    brief = False
    if not new_alerts:
        if rows:
            # Υπήρξαν alerts σήμερα αλλά έχουν ήδη σταλεί: δεν ξαναστέλνουμε.
            conn.close()
            print(f"  Τα high alerts της {today} έχουν ήδη σταλεί.")
            return False
        if today in brief_dates:
            conn.close()
            print(f"  Η ενημέρωση εξελίξεων της {today} έχει ήδη σταλεί.")
            return False
        cursor.execute("""
            SELECT rowid, source, score, summary, link, country, category, date
            FROM signals
            WHERE date = ?
            ORDER BY score DESC, rowid DESC
            LIMIT ?
        """, (today, BRIEF_TOP_N))
        new_alerts = cursor.fetchall()
        brief = True
    conn.close()

    if not new_alerts:
        print(f"  Καμία είδηση για τη {today} — δεν στάλθηκε email.")
        return False

    if brief:
        print(f"  Κανένα high alert σήμερα — αποστολή {len(new_alerts)} κορυφαίων εξελίξεων...")
    else:
        print(f"  Βρέθηκαν {len(new_alerts)} νέα high alerts — αποστολή email...")

    rows_html = ""
    for rid, src, score, summ, link, country, cat, date in new_alerts:
        if score >= 9:
            score_color = "#dc2626"
        elif score >= 6:
            score_color = "#d97706"
        else:
            score_color = "#64748b"
        link_html = (f'<a href="{link}" style="color:#2563eb">Πηγή →</a>'
                     if link and link.startswith("http") else "")
        rows_html += f"""
        <div style="background:#fff;border:1px solid #e2e8f0;border-left:4px solid {score_color};
                    border-radius:8px;padding:14px 16px;margin-bottom:10px">
          <div style="display:flex;justify-content:space-between;margin-bottom:6px">
            <span style="font-size:11px;font-weight:600;color:#374151">{src}</span>
            <span style="background:{score_color};color:#fff;font-size:12px;font-weight:700;
                         padding:2px 10px;border-radius:12px">Score {score}</span>
          </div>
          <div style="font-size:13px;color:#1f2937;line-height:1.6;margin-bottom:6px">{summ}</div>
          <div style="font-size:11px;color:#94a3b8">{cat or ''} · {country or ''} · {date} &nbsp; {link_html}</div>
        </div>"""

    now_str = now_cy().strftime("%d/%m/%Y %H:%M")
    if brief:
        subtitle = "Ημερήσια Ενημέρωση Εξελίξεων"
        banner = f"""
      <div style="background:#eff6ff;border:1px solid #bfdbfe;border-radius:8px;
                  padding:12px 16px;margin-bottom:16px">
        <div style="color:#1e3a5f;font-size:13px;font-weight:600">
          Σήμερα δεν καταγράφηκαν ειδοποιήσεις υψηλής προτεραιότητας (score ≥ {ALERT_THRESHOLD}).
          Ακολουθούν οι {len(new_alerts)} σημαντικότερες εξελίξεις της ημέρας.</div>
      </div>"""
    else:
        subtitle = "Ειδοποίηση Υψηλής Προτεραιότητας"
        banner = f"""
      <div style="background:#fef2f2;border:1px solid #fca5a5;border-radius:8px;
                  padding:12px 16px;margin-bottom:16px">
        <div style="color:#991b1b;font-size:13px;font-weight:600">
          {len(new_alerts)} νέο{'ι' if len(new_alerts)>1 else ''} alert{'s' if len(new_alerts)>1 else ''}
          score ≥ {ALERT_THRESHOLD} εντοπίστηκε{'αν' if len(new_alerts)>1 else ''} σήμερα</div>
      </div>"""

    html = f"""
    <html><body style="font-family:Arial,sans-serif;background:#f1f5f9;padding:20px;margin:0">
    <div style="max-width:640px;margin:0 auto">
      <div style="background:linear-gradient(135deg,#1e3a5f,#1e40af);border-radius:12px;
                  padding:20px 24px;margin-bottom:20px">
        <div style="color:#fff;font-size:18px;font-weight:700">Migration Intelligence — Cyprus</div>
        <div style="color:rgba(255,255,255,0.7);font-size:12px;margin-top:4px">
          {subtitle} · {now_str}</div>
      </div>{banner}
      {rows_html}
      <div style="text-align:center;padding:16px;font-size:11px;color:#94a3b8">
        Cypronetwork Consultancy Group · OSINT Migration Intelligence Agent<br>
        Περιορισμένης Κυκλοφορίας
      </div>
    </div></body></html>"""

    if brief:
        d_el = "/".join(reversed(today.split("-")))
        subject = f"[Migration Alert] Κορυφαίες εξελίξεις ημέρας — {d_el}"
    else:
        subject = (f"[Migration Alert] {len(new_alerts)} High-Priority "
                   f"Signal{'s' if len(new_alerts)>1 else ''} — {today}")
    ok = send_email(subject, html)
    if ok:
        if brief:
            sent["brief_dates"] = sorted(brief_dates | {today})[-60:]
        else:
            sent["alert_ids"] = list(already_sent | {r[0] for r in new_alerts})
            sent["alert_ids"] = sent["alert_ids"][-500:]
        save_sent_log(sent)
    return ok

'''

s = open(TARGET, encoding="utf-8").read()
assert s.count("def check_high_alerts(") == 1, "check_high_alerts δεν βρέθηκε ακριβώς μία φορά — ΔΕΝ άλλαξε τίποτα"
start = s.index("def check_high_alerts(")
end = s.index("\n# ═", start) + 1     # μέχρι το header της ενότητας «2. Pressure Index Alert»
old_func = s[start:end]
if "(v2, 15/12/2026)" in old_func:
    print("Η νέα έκδοση είναι ήδη εφαρμοσμένη. Τίποτα να κάνω.")
    sys.exit(0)
assert "ALERT_THRESHOLD" in old_func and "send_email" in old_func and len(old_func) < 6000, \
    "απρόσμενο περιεχόμενο — ΔΕΝ άλλαξε τίποτα"
assert "Pressure" in s[end:end + 200], "δεν βρέθηκε η ενότητα Pressure Index μετά τη συνάρτηση — ΔΕΝ άλλαξε τίποτα"

print(f"Βρέθηκε η σημερινή check_high_alerts(): {len(old_func.splitlines())} γραμμές.")
print(f"Νέα έκδοση: {len(NEW_FUNC.splitlines())} γραμμές (alert κάθε βράδυ, top-5 τις ήσυχες μέρες).")

if "--apply" not in sys.argv:
    print("\n(ΔΟΚΙΜΗ) Δεν γράφτηκε τίποτα. Τρέξε με --apply για εφαρμογή.")
    sys.exit(0)

shutil.copy2(TARGET, BACKUP)
tmp = TARGET + ".new"
open(tmp, "w", encoding="utf-8").write(s[:start] + NEW_FUNC + s[end:])
py_compile.compile(tmp, doraise=True)
os.replace(tmp, TARGET)
print(f"\n✅ Εφαρμόστηκε. Backup: {BACKUP}")
print(f"Rollback: cp {BACKUP} {TARGET}")
