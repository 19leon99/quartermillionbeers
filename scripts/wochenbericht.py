"""Schreibt einen kurzen Wochenrückblick für die WhatsApp-Gruppe.

Aufruf:  python scripts/wochenbericht.py daten/posts.json [JJJJ-MM-TT]

Ohne Datum wird die letzte abgeschlossene Kalenderwoche (Mo–So) genommen,
gezählt nach „Partytag“ (Bier bis 6 Uhr früh zählt zum Vorabend).
Mit Datum wird die Woche genommen, in der dieses Datum liegt.

Gezählt wird genau wie auf der Website (index.html):
- Biere der Gruppe (Woche, Abend, Tagesrekord): Summe von `biere_im_bild`
- Biere pro Person (Top 3, ewige Bestenliste, Aufsteiger, Einzelrekord):
  Anzahl der Bier-Posts
- Zählerstand und Meilensteine: korrigierte Nummer `nummer_korr`
- Serien: Partytage am Stück mit mindestens einem Bier-Post
- Prognose: Zählerstand geteilt durch die Zeit seit dem ersten Post

Der Text wird ausgegeben und – im GitHub-Actions-Lauf – als kopierbarer
Block in die Zusammenfassung des Laufs geschrieben ($GITHUB_STEP_SUMMARY).
Formatierung mit *fett* wie in WhatsApp.
"""

import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ZIEL = 250_000
MEILENSTEIN_ALLE = 500
SERIEN_TOP = 3  # laufende Tagesserie melden, wenn sie zu den Top 3 der längsten gehört
MEDAILLEN = ["🥇", "🥈", "🥉"]


def zahl(n):
    return f"{n:,}".replace(",", ".")


def komma(x, stellen):
    return f"{x:.{stellen}f}".replace(".", ",")


def uhrzeit(post):
    return post["zeit"][11:16]


def gruppe(ps, schluessel):
    """Biere der Gruppe je Schlüssel – wie auf der Website: Summe biere_im_bild."""
    c = Counter()
    for p in ps:
        c[p[schluessel]] += int(p["biere_im_bild"])
    return c


def pro_person(ps):
    """Biere je Person – wie auf der Website: Anzahl der Bier-Posts."""
    return Counter(p["person"] for p in ps)


def rangliste(c):
    # gleiche Sortierung wie die Website: absteigend, bei Gleichstand alphabetisch
    return sorted(c.items(), key=lambda x: (-x[1], x[0]))


def top3_wechsel(vorher, jetzt):
    """Meldung, wenn sich die ewige Top 3 gegenüber der Vorwoche verändert hat."""
    if not vorher:
        return None
    alt = [n for n, _ in rangliste(vorher)[:3]]
    neu = [n for n, _ in rangliste(jetzt)[:3]]
    if alt == neu:
        return None
    teile = []
    for platz, n in enumerate(neu, 1):
        if n not in alt:
            teile.append(f"{n} neu auf Platz {platz} ⬆️")
        elif alt.index(n) + 1 != platz:
            pfeil = "⬆️" if platz < alt.index(n) + 1 else "⬇️"
            teile.append(f"{n} jetzt Platz {platz} {pfeil}")
    for n in alt:
        if n not in neu:
            teile.append(f"{n} fliegt raus ⬇️")
    return "• 🔄 *Wechsel in der ewigen Top 3:* " + ", ".join(teile)


def laufende_serien(ps, bis):
    """Laufende Tagesserien, die zu den Top 3 der längsten gehören (Logik wie „Längste Serie“)."""
    tage = defaultdict(set)
    for p in ps:
        tage[p["person"]].add(date.fromisoformat(p["partytag"]))
    beste, live = {}, {}
    for n, ts in tage.items():
        ts = sorted(ts)
        k, laengste = 1, 1
        for a, b in zip(ts, ts[1:]):
            k = k + 1 if b - a == timedelta(days=1) else 1
            laengste = max(laengste, k)
        beste[n] = laengste
        if ts[-1] == bis and k >= 2:
            live[n] = k
    werte = sorted(beste.values(), reverse=True)
    grenze = werte[min(SERIEN_TOP, len(werte)) - 1]
    zeilen = []
    for n, k in sorted(live.items(), key=lambda x: (-x[1], x[0])):
        if k == beste[n] and k >= grenze:
            platz = 1 + sum(1 for v in beste.values() if v > k)
            zeilen.append(f"• 🔥 *Serie läuft:* {n} ist seit {k} Tagen am Stück dabei – "
                          f"Platz {platz} der längsten Serien und noch nicht gerissen!")
    return zeilen


def meilensteine(ps, woche):
    """Wie „Meilensteine“ auf der Website: erstes Bier der Urliste mit Nummer ≥ 500, 1.000, …"""
    urliste = []
    for p in ps:
        b, k = int(p["biere_im_bild"]), int(p["nummer_korr"])
        for i in range(b):
            urliste.append((k - b + 1 + i, p))
    hoechste = max((nr for nr, _ in urliste), default=0)
    zeilen = []
    for m in range(MEILENSTEIN_ALLE, hoechste + 1, MEILENSTEIN_ALLE):
        treffer = next((p for nr, p in urliste if nr >= m), None)
        if treffer and treffer["woche"] == woche:
            zeilen.append(f"• 🎯 Bier Nr. {zahl(m)} ging an {treffer['person']} "
                          f"({treffer['tag_label'][:2]} {uhrzeit(treffer)} Uhr)")
    return zeilen


def bericht(posts, montag):
    sonntag = montag + timedelta(days=6)
    kw = montag.isocalendar().week
    woche = montag.isoformat()
    vorwoche = (montag - timedelta(days=7)).isoformat()

    bis_jetzt = [p for p in posts if p["woche"] <= woche]   # Stand am Ende der Woche
    davor = [p for p in posts if p["woche"] < woche]        # Stand am Ende der Vorwoche
    diese = [p for p in posts if p["woche"] == woche]

    kopf = f"🍺 *Quarter Million Beers – KW {kw}* ({montag:%d.%m.}–{sonntag:%d.%m.})"
    if not diese:
        return f"{kopf}\n\nDiese Woche kein einziges Bier gepostet. Alles okay bei euch? 🥲"
    zeilen = [kopf, ""]

    # Biere der Woche, Vergleich mit Vorwoche, Wochenrekord (wie „Biere pro Woche“)
    pro_woche = gruppe(bis_jetzt, "woche")
    summe, vor = pro_woche[woche], pro_woche[vorwoche]
    vergleich = f" (Vorwoche {zahl(vor)}, {(summe - vor) / vor * 100:+.0f} %)" if vor else ""
    frueher = [v for w, v in pro_woche.items() if w < woche]
    rekord = " 🏆 *Wochenrekord!*" if frueher and summe > max(frueher) else ""
    zeilen.append(f"• *{zahl(summe)} Bier* diese Woche{vergleich}{rekord}")

    # Zählerstand (wie „Fortschritt zum Ziel“)
    stand = int(bis_jetzt[-1]["nummer_korr"])
    zeilen.append(f"• Zählerstand: *{zahl(stand)}* – noch {zahl(ZIEL - stand)} bis zur "
                  f"Viertelmillion ({komma(stand / ZIEL * 100, 2)} %)")

    # Top 3 der Woche und ewige Bestenliste (Bier-Posts je Person)
    person_woche = pro_person(diese)
    zeilen.append("• Top 3: " + ", ".join(
        f"{MEDAILLEN[i]} {n} ({v})" for i, (n, v) in enumerate(rangliste(person_woche)[:3])))
    ewig, ewig_vorher = pro_person(bis_jetzt), pro_person(davor)
    zeilen.append("• Ewige Bestenliste: " + ", ".join(
        f"{MEDAILLEN[i]} {n} ({zahl(v)})" for i, (n, v) in enumerate(rangliste(ewig)[:3])))

    # Aufsteiger: größtes Plus gegenüber der Vorwoche
    person_vor = pro_person([p for p in posts if p["woche"] == vorwoche])
    plus = {n: v - person_vor[n] for n, v in person_woche.items()}
    n, d = min(plus.items(), key=lambda x: (-x[1], -person_woche[x[0]], x[0]))
    if d > 0:
        zeilen.append(f"• 📈 Aufsteiger der Woche: {n} ({person_vor[n]} → {person_woche[n]}, +{d})")

    # Stärkster Abend (wie „Biere pro Tag“)
    pro_tag = gruppe(diese, "partytag")
    label = {p["partytag"]: p["tag_label"] for p in diese}
    tag, menge = rangliste(pro_tag)[0]
    zeilen.append(f"• Stärkster Abend: {label[tag]} mit {zahl(menge)} Bier")

    # --- Nur wenn es passiert ---------------------------------------------
    # Neuer Tagesrekord der Gruppe
    tage_vorher = gruppe(davor, "partytag")
    if tage_vorher and menge > max(tage_vorher.values()):
        zeilen.append(f"• 🏆 *Neuer Tagesrekord:* {label[tag]} mit {zahl(menge)} Bier "
                      f"(bisher {zahl(max(tage_vorher.values()))})")
    # Neuer Einzelrekord (wie „Rekordtage“: Bier-Posts einer Person an einem Partytag)
    einzel_vorher = Counter((p["person"], p["partytag"]) for p in davor)
    einzel = Counter((p["person"], p["partytag"]) for p in diese)
    (n, t), v = min(einzel.items(), key=lambda x: (-x[1], x[0][1], x[0][0]))
    if einzel_vorher and v > max(einzel_vorher.values()):
        zeilen.append(f"• 🏆 *Neuer Einzelrekord:* {n} mit {v} Bier an einem Abend ({label[t]}, "
                      f"bisher {max(einzel_vorher.values())})")
    # Wechsel in der ewigen Top 3
    wechsel = top3_wechsel(ewig_vorher, ewig)
    if wechsel:
        zeilen.append(wechsel)
    # Laufende Tagesserie unter den längsten
    zeilen += laufende_serien(bis_jetzt, sonntag)
    # -----------------------------------------------------------------------

    # Wer war dabei, wer ist neu
    neu = sorted(set(person_woche) - set(ewig_vorher))
    zeile = f"• 👥 {len(person_woche)} Leute haben mitgetrunken"
    if neu:
        zeile += f" – neu dabei: {', '.join(neu)} 👋"
    zeilen.append(zeile)

    # Meilensteine dieser Woche
    zeilen += meilensteine(bis_jetzt, woche)

    # Prognose wie auf der Website: Zählerstand / Zeit seit dem ersten Post
    # (Berliner Zeit inkl. Sommerzeit, wie im Browser)
    berlin = ZoneInfo("Europe/Berlin")
    start = datetime.fromisoformat(posts[0]["zeit"]).replace(tzinfo=berlin)
    ende = datetime.fromisoformat(bis_jetzt[-1]["zeit"]).replace(tzinfo=berlin)
    pro_tag_schnitt = stand / ((ende.timestamp() - start.timestamp()) / 86400)
    ankunft = datetime.fromtimestamp(start.timestamp() + ZIEL / pro_tag_schnitt * 86400, berlin)
    zeilen.append(f"• ⏳ Prognose: Die Viertelmillion ist am {ankunft:%d.%m.%Y} voll. Da geht noch was!")

    return "\n".join(zeilen)


def main(daten, datum=None):
    posts = json.loads(Path(daten).read_text(encoding="utf-8"))
    posts.sort(key=lambda p: p["zeit"])
    if datum:
        tag = date.fromisoformat(datum)
        montag = tag - timedelta(days=tag.weekday())
    else:
        heute = datetime.now(ZoneInfo("Europe/Berlin")).date()
        montag = heute - timedelta(days=heute.weekday() + 7)

    text = bericht(posts, montag)
    print(text)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## 📣 Wochenrückblick für die WhatsApp-Gruppe\n\n"
                    "Über den Kopieren-Knopf oben rechts im Kasten kopieren und in die Gruppe schicken.\n\n"
                    "```text\n" + text + "\n```\n\n")


if __name__ == "__main__":
    main(*sys.argv[1:3])
