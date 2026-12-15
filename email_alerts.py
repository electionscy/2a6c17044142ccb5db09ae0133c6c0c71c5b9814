"""
Φάση Δ — Email Alert System (Resend SMTP)
Τρεις τύποι αποστολής:
  1. ALERT:   signals με score ≥ 8 (κρίσιμες ειδήσεις)
  2. PRESSURE: Δείκτης Πίεσης ≥ 50 (MODERATE/HIGH)
  3. REPORT:  Ημερήσια Αναφορά PDF (κάθε μέρα, συνημμένο)

Αποστολή μέσω Resend SMTP από επαληθευμένο domain cypronetwork.com
(SPF/DKIM/DMARC) — απαραίτητο για παράδοση σε κυβερνητικούς mail servers.
"""
import sqlite3
import smtplib
import ssl
import json
import os
import glob
import logging
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from email.utils import formataddr

try:
    from zoneinfo import ZoneInfo
    CY_TZ = ZoneInfo("Asia/Nicosia")
except ImportError:
    import pytz
    CY_TZ = pytz.timezone("Asia/Nicosia")

BASE_DIR = "/home/agent/migration_agent"


def now_cy():
    return datetime.now(CY_TZ)


# ══════════════════════════════════════════════════════════════════
# Φόρτωση .env (γίνεται στο import ώστε να δουλεύει και σε manual run)
# ══════════════════════════════════════════════════════════════════
def load_env():
    env_path = os.path.join(BASE_DIR, ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


load_env()

# ── Config: Resend SMTP ──
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.resend.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")

MAIL_FROM = os.getenv("MAIL_FROM",
                      "OSINT Migration Intelligence <osint@cypronetwork.com>")
REPLY_TO = os.getenv("MAIL_REPLY_TO", "marketing@cypronetwork.com")

RECIPIENTS = [
    "mixalispolidorou@gmail.com",
    "marketing@cypronetwork.com",
    "crousos@mip.gov.cy",
    "lkaoullas@mip.gov.cy",
    "phadjinicolaou@mip.gov.cy",
    "anikolaidou@pio.moi.gov.cy",
    "sviolari@asylum.mip.gov.cy",
    "lantoniou@asylum.mip.gov.cy",
]

DB_PATH     = os.path.join(BASE_DIR, "migration_data.db")
PI_PATH     = os.path.join(BASE_DIR, "pressure_index.json")
SENT_LOG    = os.path.join(BASE_DIR, "alerts_sent.json")
REPORTS_DIR = os.path.join(BASE_DIR, "reports")

ALERT_THRESHOLD    = 8    # score ≥ 8 → alert email
PRESSURE_THRESHOLD = 50   # index ≥ 50 → pressure email

logging.basicConfig(filename=os.path.join(BASE_DIR, "dashboard.log"),
                    level=logging.INFO,
                    format="%(asctime)s | %(levelname)s | %(message)s")


def load_sent_log():
    if os.path.exists(SENT_LOG):
        try:
            with open(SENT_LOG) as f:
                return json.load(f)
        except Exception:
            pass
    return {"alert_ids": [], "pressure_dates": [], "report_dates": []}


def save_sent_log(log):
    with open(SENT_LOG, "w") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)


# ══════════════════════════════════════════════════════════════════
# Αποστολή email — με ρητή καταγραφή ανά παραλήπτη
# ══════════════════════════════════════════════════════════════════
def send_email(subject, html_body, attachment_path=None, text_body=None):
    """
    Αποστολή μέσω Resend SMTP σε όλους τους RECIPIENTS.
    Το sendmail() επιστρέφει dict με τους παραλήπτες που ΑΠΟΡΡΙΦΘΗΚΑΝ —
    καταγράφεται ρητά ώστε καμία αποτυχία να μη χάνεται σιωπηλά.
    """
    if not SMTP_PASS:
        logging.error("RESEND_API_KEY δεν βρέθηκε στο .env — αποστολή ακυρώθηκε.")
        print("  ❌ Λείπει το RESEND_API_KEY από το .env")
        return False

    msg = MIMEMultipart("mixed")
    msg["Subject"]  = subject
    msg["From"]     = MAIL_FROM
    msg["To"]       = ", ".join(RECIPIENTS)
    msg["Reply-To"] = REPLY_TO

    alt = MIMEMultipart("alternative")
    if text_body:
        alt.attach(MIMEText(text_body, "plain", "utf-8"))
    alt.attach(MIMEText(html_body, "html", "utf-8"))
    msg.attach(alt)

    # Συνημμένο PDF (αν υπάρχει)
    if attachment_path and os.path.exists(attachment_path):
        with open(attachment_path, "rb") as f:
            part = MIMEApplication(f.read(), _subtype="pdf")
        part.add_header("Content-Disposition", "attachment",
                        filename=os.path.basename(attachment_path))
        msg.attach(part)
        logging.info(f"Attached: {os.path.basename(attachment_path)}")

    try:
        context = ssl.create_default_context()
        if SMTP_PORT == 465:
            server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT,
                                      context=context, timeout=30)
        else:
            server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30)
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()

        with server:
            server.login(SMTP_USER, SMTP_PASS)
            refused = server.sendmail(MAIL_FROM, RECIPIENTS, msg.as_string())

        if refused:
            for addr, err in refused.items():
                logging.error(f"ΑΠΟΡΡΙΦΘΗΚΕ: {addr} → {err}")
                print(f"  ⚠️  Απορρίφθηκε: {addr} → {err}")
            delivered = [r for r in RECIPIENTS if r not in refused]
            logging.info(f"Email '{subject}' → OK: {len(delivered)}/"
                         f"{len(RECIPIENTS)}")
            print(f"  ✅ Παραδόθηκε σε {len(delivered)}/{len(RECIPIENTS)} "
                  f"παραλήπτες")
        else:
            logging.info(f"Email '{subject}' → ΟΛΟΙ οι {len(RECIPIENTS)} "
                         f"παραλήπτες δέχτηκαν")
            print(f"  ✅ Στάλθηκε σε όλους τους {len(RECIPIENTS)} παραλήπτες")
        return True

    except smtplib.SMTPAuthenticationError as e:
        logging.error(f"Resend authentication failed: {e}")
        print(f"  ❌ Σφάλμα authentication — έλεγξε το RESEND_API_KEY: {e}")
        return False
    except Exception as e:
        logging.error(f"Email failed: {e}")
        print(f"  ❌ Αποτυχία αποστολής: {e}")
        return False


# ══════════════════════════════════════════════════════════════════
# 1. High Alerts (score ≥ 8)
# ══════════════════════════════════════════════════════════════════
def check_high_alerts(day=None):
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

# ══════════════════════════════════════════════════════════════════
# 2. Pressure Index Alert (≥ 50)
# ══════════════════════════════════════════════════════════════════
def check_pressure_alert():
    """Έλεγχος αν ο Δείκτης Πίεσης ≥ 50 και δεν έχει σταλεί σήμερα."""
    if not os.path.exists(PI_PATH):
        print("  Δεν βρέθηκε pressure_index.json.")
        return False

    with open(PI_PATH) as f:
        pi = json.load(f)

    index = pi.get("today_index", 0)
    risk  = pi.get("today_risk", "")
    color = pi.get("today_risk_color", "#2563eb")

    if index < PRESSURE_THRESHOLD:
        print(f"  Δείκτης {index:.1f} < {PRESSURE_THRESHOLD} — "
              f"δεν απαιτείται ειδοποίηση.")
        return False

    sent = load_sent_log()
    today = now_cy().strftime("%Y-%m-%d")
    if today in sent.get("pressure_dates", []):
        print(f"  Pressure alert ήδη εστάλη σήμερα ({today}).")
        return False

    print(f"  Δείκτης {index:.1f} ({risk}) ≥ {PRESSURE_THRESHOLD} — "
          f"αποστολή pressure alert...")

    comp     = pi.get("components", {})
    forecast = pi.get("forecast", [])
    interp   = pi.get("interpretation", "")
    now_str  = now_cy().strftime("%d/%m/%Y %H:%M")

    risk_labels = {"MINIMAL": "Ελάχιστη", "LOW": "Χαμηλή",
                   "MODERATE": "Μέτρια", "HIGH": "Υψηλή"}

    fc_html = ""
    for d in forecast[:7]:
        fc_color = d.get("risk_color", "#64748b")
        fc_html += f"""
        <tr>
          <td style="padding:6px 10px;font-size:12px;color:#374151">{d['day']} {d['date'][5:]}</td>
          <td style="padding:6px 10px;text-align:center;font-weight:700;color:{fc_color}">{d['index']:.0f}</td>
          <td style="padding:6px 10px;text-align:center;font-size:11px;color:{fc_color};font-weight:600">{d['risk']}</td>
        </tr>"""

    html = f"""
    <html><body style="font-family:Arial,sans-serif;background:#f1f5f9;padding:20px;margin:0">
    <div style="max-width:640px;margin:0 auto">
      <div style="background:linear-gradient(135deg,#1e3a5f,#1e40af);border-radius:12px;
                  padding:20px 24px;margin-bottom:20px">
        <div style="color:#fff;font-size:18px;font-weight:700">Migration Intelligence — Cyprus</div>
        <div style="color:rgba(255,255,255,0.7);font-size:12px;margin-top:4px">
          Ειδοποίηση Μεταναστευτικής Πίεσης · {now_str}</div>
      </div>

      <div style="background:#fff;border:1px solid #e2e8f0;border-radius:10px;
                  padding:20px;margin-bottom:16px;text-align:center">
        <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;
                    letter-spacing:0.8px;margin-bottom:8px">Δείκτης Μεταναστευτικής Πίεσης</div>
        <div style="font-size:52px;font-weight:700;color:{color};line-height:1">{index:.0f}</div>
        <div style="margin-top:8px">
          <span style="background:{color}20;color:{color};border:1px solid {color}40;
                       font-size:13px;font-weight:600;padding:4px 16px;border-radius:20px">
            {risk_labels.get(risk,risk)} Πίεση</span>
        </div>
      </div>

      <div style="background:#eff6ff;border-left:4px solid #2563eb;border-radius:6px;
                  padding:12px 16px;margin-bottom:16px;font-size:13px;color:#1e3a5f;line-height:1.7">
        <b>Ανάλυση:</b> {interp}
      </div>

      <div style="background:#fff;border:1px solid #e2e8f0;border-radius:10px;
                  padding:16px;margin-bottom:16px">
        <div style="font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;
                    letter-spacing:0.8px;margin-bottom:12px">Συνιστώσες Μοντέλου</div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
          <div style="background:#f8fafc;border-radius:6px;padding:10px;border-left:3px solid #2563eb">
            <div style="font-size:10px;color:#94a3b8">Anchor αφίξεων</div>
            <div style="font-size:18px;font-weight:700;color:#2563eb">{comp.get('arrivals_anchor',0):.0f}/100</div>
          </div>
          <div style="background:#f8fafc;border-radius:6px;padding:10px;border-left:3px solid #16a34a">
            <div style="font-size:10px;color:#94a3b8">Flow gate</div>
            <div style="font-size:18px;font-weight:700;color:#16a34a">×{comp.get('flow_gate',0)}</div>
          </div>
          <div style="background:#f8fafc;border-radius:6px;padding:10px;border-left:3px solid #d97706">
            <div style="font-size:10px;color:#94a3b8">Transit bump</div>
            <div style="font-size:18px;font-weight:700;color:#d97706">+{comp.get('transit_bump',0):.0f}</div>
          </div>
          <div style="background:#f8fafc;border-radius:6px;padding:10px;border-left:3px solid #dc2626">
            <div style="font-size:10px;color:#94a3b8">Conflict modifier</div>
            <div style="font-size:18px;font-weight:700;color:#dc2626">+{comp.get('conflict_modifier',0):.0f}</div>
          </div>
        </div>
      </div>

      <div style="background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:16px;margin-bottom:16px">
        <div style="font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;
                    letter-spacing:0.8px;margin-bottom:12px">Πρόβλεψη 7 Ημερών</div>
        <table style="width:100%;border-collapse:collapse">
          <tr style="background:#f8fafc">
            <th style="padding:6px 10px;text-align:left;font-size:11px;color:#6b7280">Ημέρα</th>
            <th style="padding:6px 10px;text-align:center;font-size:11px;color:#6b7280">Δείκτης</th>
            <th style="padding:6px 10px;text-align:center;font-size:11px;color:#6b7280">Κατηγορία</th>
          </tr>
          {fc_html}
        </table>
      </div>

      <div style="text-align:center;padding:16px;font-size:11px;color:#94a3b8">
        Cypronetwork Consultancy Group · OSINT Migration Intelligence Agent<br>
        Περιορισμένης Κυκλοφορίας
      </div>
    </div></body></html>"""

    subject = (f"[Migration Pressure] Δείκτης {index:.0f}/100 — "
               f"{risk_labels.get(risk,risk)} Πίεση · {today}")
    ok = send_email(subject, html)
    if ok:
        sent.setdefault("pressure_dates", []).append(today)
        sent["pressure_dates"] = sent["pressure_dates"][-90:]
        save_sent_log(sent)
    return ok


# ══════════════════════════════════════════════════════════════════
# 3. Ημερήσια Αναφορά PDF — ΝΕΟ
# ══════════════════════════════════════════════════════════════════
def find_todays_report():
    """Εντοπισμός του PDF της ημέρας· fallback στο πιο πρόσφατο."""
    today = now_cy().strftime("%Y-%m-%d")
    expected = os.path.join(REPORTS_DIR, f"OSINT_Report_{today}.pdf")
    if os.path.exists(expected):
        return expected, today

    pdfs = sorted(glob.glob(os.path.join(REPORTS_DIR, "OSINT_Report_*.pdf")))
    if pdfs:
        latest = pdfs[-1]
        date_str = os.path.basename(latest).replace(
            "OSINT_Report_", "").replace(".pdf", "")
        logging.warning(f"Δεν βρέθηκε report για {today} — "
                        f"χρήση πιο πρόσφατου: {date_str}")
        return latest, date_str
    return None, today


def send_daily_report(force=False):
    """Αποστολή της Ημερήσιας Αναφοράς PDF ως συνημμένο σε όλους."""
    pdf_path, date_str = find_todays_report()

    if not pdf_path:
        print("  ❌ Δεν βρέθηκε κανένα PDF report στο reports/")
        logging.error("Daily report: δεν βρέθηκε PDF")
        return False

    sent = load_sent_log()
    if not force and date_str in sent.get("report_dates", []):
        print(f"  Η αναφορά {date_str} έχει ήδη σταλεί.")
        return False

    # Σύντομη σύνοψη από τη βάση για το σώμα του email
    total = high = 0
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT COUNT(*), SUM(CASE WHEN score >= 8 THEN 1 ELSE 0 END) "
                  "FROM signals WHERE date = ?", (date_str,))
        r = c.fetchone()
        conn.close()
        total = r[0] or 0
        high = r[1] or 0
    except Exception as e:
        logging.warning(f"Daily report summary query failed: {e}")

    pi_index, pi_risk = "—", "—"
    if os.path.exists(PI_PATH):
        try:
            pi = json.load(open(PI_PATH))
            pi_index = f"{pi['today_index']:.0f}/100"
            risk_map = {"MINIMAL": "Ελάχιστη", "LOW": "Χαμηλή",
                        "MODERATE": "Μέτρια", "HIGH": "Υψηλή"}
            pi_risk = risk_map.get(pi["today_risk"], pi["today_risk"])
        except Exception:
            pass

    d = datetime.strptime(date_str, "%Y-%m-%d").strftime("%d/%m/%Y")
    now_str = now_cy().strftime("%d/%m/%Y %H:%M")

    html = f"""
    <html><body style="font-family:Arial,sans-serif;background:#f1f5f9;padding:20px;margin:0">
    <div style="max-width:640px;margin:0 auto">
      <div style="background:linear-gradient(135deg,#1e3a5f,#1e40af);border-radius:12px;
                  padding:20px 24px;margin-bottom:20px">
        <div style="color:#fff;font-size:18px;font-weight:700">Migration Intelligence — Cyprus</div>
        <div style="color:rgba(255,255,255,0.7);font-size:12px;margin-top:4px">
          Ημερήσια Αναφορά · {d}</div>
      </div>

      <div style="background:#fff;border:1px solid #e2e8f0;border-radius:10px;
                  padding:20px;margin-bottom:16px;font-size:14px;color:#1f2937;line-height:1.7">
        Επισυνάπτεται η Ημερήσια Αναφορά Μεταναστευτικής Πίεσης
        για την <b>{d}</b>.
      </div>

      <div style="background:#fff;border:1px solid #e2e8f0;border-radius:10px;
                  padding:16px;margin-bottom:16px">
        <table style="width:100%;border-collapse:collapse;font-size:13px;color:#1f2937">
          <tr>
            <td style="padding:8px 10px;border-bottom:1px solid #f1f5f9">Σύνολο signals ημέρας</td>
            <td style="padding:8px 10px;border-bottom:1px solid #f1f5f9;text-align:right;
                       font-weight:700;color:#2563eb">{total}</td>
          </tr>
          <tr>
            <td style="padding:8px 10px;border-bottom:1px solid #f1f5f9">Cyprus Alerts (score ≥ 8)</td>
            <td style="padding:8px 10px;border-bottom:1px solid #f1f5f9;text-align:right;
                       font-weight:700;color:#dc2626">{high}</td>
          </tr>
          <tr>
            <td style="padding:8px 10px">Δείκτης Μεταναστευτικής Πίεσης</td>
            <td style="padding:8px 10px;text-align:right;font-weight:700;color:#1e3a5f">
              {pi_index} · {pi_risk}</td>
          </tr>
        </table>
      </div>

      <div style="background:#eff6ff;border-left:4px solid #2563eb;border-radius:6px;
                  padding:12px 16px;margin-bottom:16px;font-size:13px;color:#1e3a5f;line-height:1.7">
        Πλήρης ανάλυση και ιστορικά στοιχεία στον πίνακα ελέγχου:<br>
        <a href="https://migagent.cypronetwork-migagent.com"
           style="color:#2563eb;font-weight:600">migagent.cypronetwork-migagent.com</a>
      </div>

      <div style="text-align:center;padding:16px;font-size:11px;color:#94a3b8">
        Παραγωγή: {now_str}<br>
        Cypronetwork Consultancy Group · OSINT Migration Intelligence Agent<br>
        Περιορισμένης Κυκλοφορίας
      </div>
    </div></body></html>"""

    text = (f"Ημερήσια Αναφορά Μεταναστευτικής Πίεσης — {d}\n\n"
            f"Σύνολο signals: {total}\n"
            f"Cyprus Alerts (score >= 8): {high}\n"
            f"Δείκτης Πίεσης: {pi_index} ({pi_risk})\n\n"
            f"Επισυνάπτεται η πλήρης αναφορά σε μορφή PDF.\n"
            f"Πίνακας ελέγχου: https://migagent.cypronetwork-migagent.com\n\n"
            f"Cypronetwork Consultancy Group\n"
            f"Περιορισμένης Κυκλοφορίας")

    subject = f"Ημερήσια Αναφορά Μεταναστευτικής Πίεσης — {d}"
    print(f"  Αποστολή αναφοράς {date_str} "
          f"({os.path.basename(pdf_path)})...")

    ok = send_email(subject, html, attachment_path=pdf_path, text_body=text)
    if ok:
        sent.setdefault("report_dates", []).append(date_str)
        sent["report_dates"] = sent["report_dates"][-90:]
        save_sent_log(sent)
    return ok


# ══════════════════════════════════════════════════════════════════
def main():
    import sys
    force = "--force" in sys.argv

    print("\n── Φάση Δ: Email System (Resend) ──")
    print(f"  Ώρα Κύπρου: {now_cy().strftime('%d/%m/%Y %H:%M')}")
    print(f"  Αποστολέας: {MAIL_FROM}")
    print(f"  Παραλήπτες: {len(RECIPIENTS)}")
    print()

    print("1. Έλεγχος high alerts (score ≥ 8)...")
    check_high_alerts()

    print()
    print("2. Έλεγχος pressure index (≥ 50)...")
    check_pressure_alert()

    print()
    print("3. Αποστολή Ημερήσιας Αναφοράς PDF...")
    send_daily_report(force=force)

    print("\n✅ Email system complete.")


if __name__ == "__main__":
    main()
