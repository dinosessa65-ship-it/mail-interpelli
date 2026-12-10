#!/usr/bin/env python3
"""
InterpelloAlert — Inglese & Sostegno (Campania & Lombardia)
Monitora 17 USP e 8 gradi/classi attivi.
- Analizza sia il testo HTML sia l'URL/nome decodificato degli allegati .pdf
- Aggiorna automaticamente data.json (ultimi 150 interpelli) per la Web App
- Notifiche Email (Gmail SMTP): ATTIVE
- Notifiche Telegram: DISATTIVATE
"""

import json
import os
import re
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from urllib.parse import urljoin, unquote

import requests
from bs4 import BeautifulSoup

ENABLE_EMAIL = True
ENABLE_TELEGRAM = False

EMAIL_USER = os.environ.get("EMAIL_USER", "")
EMAIL_PASS = os.environ.get("EMAIL_PASS", "")
EMAIL_TO = os.environ.get("EMAIL_TO", "")

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

SEEN_FILE = Path("seen.json")
DATA_FILE = Path("data.json")
MAX_ITEMS = 150

USP_SOURCES = [
    {"regione": "Campania", "provincia": "Napoli", "url": "https://www.uat-napoli.it/tag/interpelli-personale-docente/"},
    {"regione": "Campania", "provincia": "Avellino", "url": "https://atavellino.it/avvisi/"},
    {"regione": "Campania", "provincia": "Benevento", "url": "https://www.uspbenevento.it/uat/"},
    {"regione": "Campania", "provincia": "Caserta", "url": "https://www.uat-caserta.it/"},
    {"regione": "Campania", "provincia": "Salerno", "url": "https://www.mim.gov.it/web/miur-usr-campania/uat-salerno"},
    {"regione": "Lombardia", "provincia": "Bergamo", "url": "https://www.mim.gov.it/web/bergamo/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Brescia", "url": "https://www.mim.gov.it/web/brescia/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Como", "url": "https://www.mim.gov.it/web/como/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Cremona", "url": "https://www.mim.gov.it/web/cremona/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Lecco", "url": "https://www.mim.gov.it/web/lecco/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Lodi", "url": "https://www.mim.gov.it/web/lodi/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Mantova", "url": "https://www.mim.gov.it/web/mantova/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Milano", "url": "https://www.mim.gov.it/web/milano/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Monza e Brianza", "url": "https://www.mim.gov.it/web/monza-brianza/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Pavia", "url": "https://www.mim.gov.it/web/pavia/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Sondrio", "url": "https://www.mim.gov.it/web/sondrio/interpelli-ricerca-supplenti"},
    {"regione": "Lombardia", "provincia": "Varese", "url": "https://www.mim.gov.it/web/varese/interpelli-ricerca-supplenti"},
]

CATEGORIES = [
    {"id": "eng_primaria", "area": "Inglese", "emoji": "🇬🇧", "label": "Primaria Inglese", "keywords": ["eeil","eeee","specialista inglese","lingua inglese primaria","inglese primaria","inglese sc primaria"]},
    {"id": "eng_sec1", "area": "Inglese", "emoji": "🇬🇧", "label": "Secondaria I grado Inglese", "keywords": ["am2b","ab25","inglese i grado","inglese primo grado"]},
    {"id": "eng_sec2", "area": "Inglese", "emoji": "🇬🇧", "label": "Secondaria II grado Inglese", "keywords": ["as2b","ab24","inglese ii grado","inglese secondo grado"]},
    {"id": "eng_bb02", "area": "Inglese", "emoji": "🇬🇧", "label": "Conversazione Inglese", "keywords": ["bb02","conversazione inglese","conversazione in lingua inglese"]},
    {"id": "sost_infanzia", "area": "Sostegno", "emoji": "🧩", "label": "Sostegno Infanzia", "keywords": ["adaa","sostegno infanzia","posto sostegno infanzia","eh infanzia"]},
    {"id": "sost_primaria", "area": "Sostegno", "emoji": "🧩", "label": "Sostegno Primaria", "keywords": ["adee","sostegno primaria","posto sostegno primaria","eh","ch","dh"]},
    {"id": "sost_sec1", "area": "Sostegno", "emoji": "🧩", "label": "Sostegno Secondaria I grado", "keywords": ["admm","sostegno i grado","sostegno primo grado","sostegno medie","sostegno secondaria i grado"]},
    {"id": "sost_sec2", "area": "Sostegno", "emoji": "🧩", "label": "Sostegno Secondaria II grado", "keywords": ["adss","sostegno ii grado","sostegno secondo grado","sostegno superiori","ad01","ad02","ad03","ad04"]},
]

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; InterpelloAlertBot/3.0)"}


def normalize_text(raw: str) -> str:
    """Decodifica URL (%20, ecc.) e converte separatori (_, -, ., /) in spazi."""
    decoded = unquote(raw or "")
    return re.sub(r"[_\-./\\?=&%]+", " ", decoded).strip()


def load_seen() -> set:
    if SEEN_FILE.exists():
        try:
            return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
        except Exception:
            return set()
    return set()


def save_seen(seen: set) -> None:
    SEEN_FILE.write_text(
        json.dumps(sorted(seen), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def load_data_items() -> list:
    if DATA_FILE.exists():
        try:
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            return data.get("items", []) if isinstance(data, dict) else []
        except Exception:
            return []
    return []


def save_data_items(items: list) -> None:
    payload = {
        "updated_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "items": items[:MAX_ITEMS],
    }
    DATA_FILE.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def send_email_notification(new_items: list) -> None:
    if not ENABLE_EMAIL or not new_items:
        return
    if not (EMAIL_USER and EMAIL_PASS and EMAIL_TO):
        print("[DRY-RUN EMAIL] Variabili EMAIL_USER/EMAIL_PASS/EMAIL_TO non impostate.")
        return

    subject = (
        f"🔔 {len(new_items)} Nuov{'o' if len(new_items) == 1 else 'i'} Interpell{'o' if len(new_items) == 1 else 'i'} "
        f"({new_items[0]['province']})"
    )

    cards_html = ""
    for it in new_items:
        badge_bg = "#eef2ff" if it["area"] == "Inglese" else "#f3e8ff"
        badge_fg = "#1d4ed8" if it["area"] == "Inglese" else "#6b21a8"
        cards_html += f"""
        <div style="border:1px solid #e2e8f0;border-radius:12px;padding:14px;margin-bottom:12px;background:#ffffff;">
          <div style="margin-bottom:6px;">
            <span style="background:{badge_bg};color:{badge_fg};padding:3px 8px;border-radius:6px;font-size:12px;font-weight:bold;">
              {it['classLabel']}
            </span>
            <span style="background:#f1f5f9;color:#334155;padding:3px 8px;border-radius:6px;font-size:12px;font-weight:bold;margin-left:6px;">
              {it['province']} ({it['region']})
            </span>
            <span style="background:#fef3c7;color:#92400e;padding:3px 8px;border-radius:6px;font-size:12px;font-weight:bold;margin-left:6px;">
              {it['source']}
            </span>
          </div>
          <h3 style="margin:6px 0;font-size:15px;color:#0f172a;">{it['school']}</h3>
          <p style="margin:4px 0 10px;font-size:13px;color:#475569;">{it['details']} ({it['matchInfo']})</p>
          <a href="{it['url']}" style="display:inline-block;background:#4f46e5;color:#ffffff;text-decoration:none;padding:8px 14px;border-radius:8px;font-size:13px;font-weight:bold;">
            Apri Bando / PDF ↗
          </a>
        </div>
        """

    html_body = f"""
    <html>
      <body style="font-family:Arial,sans-serif;background:#f8fafc;padding:16px;color:#1e293b;">
        <h2 style="color:#1e1b4b;margin-top:0;">InterpelloAlert — Nuovi Avvisi Rilevati</h2>
        {cards_html}
        <p style="font-size:11px;color:#64748b;">Aggiornamento automatico generato da GitHub Actions.</p>
      </body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = EMAIL_USER
    msg["To"] = EMAIL_TO
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
        server.login(EMAIL_USER, EMAIL_PASS)
        server.sendmail(EMAIL_USER, [EMAIL_TO], msg.as_string())
    print(f"[EMAIL] Inviata notifica con {len(new_items)} interpelli a {EMAIL_TO}")


def send_telegram_notification(it: dict) -> None:
    if not ENABLE_TELEGRAM or not (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        return
    emoji = "🇬🇧" if it["area"] == "Inglese" else "🧩"
    text = (
        f"{emoji} <b>Nuovo Interpello</b>\n"
        f"📍 <b>{it['province']}</b> ({it['region']})\n"
        f"🏷️ <b>{it['classLabel']}</b>\n"
        f"📝 {it['school']}\n"
        f"🔎 {it['source']} — {it['matchInfo']}\n"
        f"🔗 <a href=\"{it['url']}\">Apri Avviso / PDF</a>"
    )
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(
        url,
        json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"},
        timeout=15,
    )


def match_categories(norm_html: str, norm_pdf: str, is_pdf: bool):
    matched = []
    source_html = False
    source_pdf = False
    for cat in CATEGORIES:
        regex = re.compile(
            r"\b(" + "|".join(re.escape(k).replace(r"\ ", r"\s+") for k in cat["keywords"]) + r")\b",
            re.IGNORECASE,
        )
        m_html = regex.findall(norm_html)
        m_pdf = regex.findall(norm_pdf) if is_pdf else []
        if m_html or m_pdf:
            if m_html:
                source_html = True
            if m_pdf:
                source_pdf = True
            terms = sorted({m.upper() for m in (m_html + m_pdf)})
            matched.append((cat, terms))
    return matched, source_html, source_pdf


def check_usp(source: dict, seen: set) -> list:
    found = []
    try:
        resp = requests.get(source["url"], headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except Exception as exc:
        print(f"[ERRORE] {source['provincia']}: {exc}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    today_str = datetime.now().strftime("%d/%m/%Y")

    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if not href or href.startswith("#") or href.startswith("javascript:"):
            continue

        full_url = urljoin(source["url"], href)
        if full_url in seen:
            continue

        text_html = link.get_text(" ", strip=True)
        norm_html = normalize_text(text_html)
        is_pdf = ".pdf" in full_url.lower()
        filename = unquote(full_url.split("/")[-1])
        norm_pdf = normalize_text(filename)

        matched, from_html, from_pdf = match_categories(norm_html, norm_pdf, is_pdf)
        if not matched:
            continue

        primary_cat, terms = matched[0]
        source_type = "PDF URL" if (from_pdf and not from_html) else "HTML"
        item = {
            "id": f"live-{abs(hash(full_url))}",
            "badgeType": "Live USP",
            "area": primary_cat["area"],
            "gradeId": primary_cat["id"],
            "date": today_str,
            "region": source["regione"],
            "province": source["provincia"],
            "school": text_html if len(text_html) > 5 else f"Avviso PDF ({source['provincia']})",
            "classLabel": primary_cat["label"],
            "details": f"Rilevato automaticamente da {source['provincia']}",
            "source": source_type,
            "matchInfo": f"Match {source_type}: {', '.join(terms)}",
            "pdfFilename": filename if is_pdf else "",
            "url": full_url,
        }
        found.append(item)
        seen.add(full_url)
        send_telegram_notification(item)

    return found


def main() -> None:
    seen = load_seen()
    existing_items = load_data_items()
    new_items = []

    for src in USP_SOURCES:
        new_items.extend(check_usp(src, seen))

    if new_items:
        all_items = new_items + existing_items
        save_data_items(all_items)
        save_seen(seen)
        send_email_notification(new_items)
        print(f"Trovati {len(new_items)} nuovi interpelli. data.json aggiornato.")
    else:
        save_data_items(existing_items)
        print("Nessun nuovo interpello rilevato.")


if __name__ == "__main__":
    main()
