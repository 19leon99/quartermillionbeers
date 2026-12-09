"""Schreibt einen kurzen Wochenrückblick für die WhatsApp-Gruppe.

Aufruf:  python scripts/wochenbericht.py daten/posts.json [JJJJ-MM-TT]

Ohne Datum wird die letzte abgeschlossene Kalenderwoche (Mo–So) genommen,
gezählt nach „Partytag“ (Bier bis 6 Uhr früh zählt zum Vorabend).
Mit Datum wird die Woche genommen, in der dieses Datum liegt.

Der Text wird ausgegeben und – im GitHub-Actions-Lauf – als kopierbarer
Block in die Zusammenfassung des Laufs geschrieben ($GITHUB_STEP_SUMMARY).
Formatierung mit *fett* und _kursiv_ wie in WhatsApp.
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
MEDAILLEN = ["🥇", "🥈", "🥉"]
TAGESWECHSEL = 6
WOCHENTAGE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def zahl(n):
    return f"{n:,}".replace(",", ".")


def uhrzeit(post):
    return post["zeit"][11:16]


def bericht(posts, montag):
    sonntag = montag + timedelta(days=6)
    kw = montag.isocalendar().week
    woche = montag.isoformat()

    pro_woche = Counter()
    for p in posts:
        pro_woche[p["woche"]] += int(p["biere_gezaehlt"])
    diese = [p for p in posts if p["woche"] == woche]
    summe = pro_woche[woche]

    kopf = f"🍺 *Quarter Million Beers – KW {kw}* ({montag:%d.%m.}–{sonntag:%d.%m.})"
    if not diese:
        return f"{kopf}\n\nDiese Woche kein einziges Bier gepostet. Alles okay bei euch? 🥲"

    zeilen = [kopf, ""]

    # Bier der Woche + Vergleich mit Vorwoche, Rekord
    vorwoche = pro_woche[(montag - timedelta(days=7)).isoformat()]
    vergleich = ""
    if vorwoche:
        diff = (summe - vorwoche) / vorwoche * 100
        vergleich = f" (Vorwoche {zahl(vorwoche)}, {diff:+.0f} %)"
    frueher = [v for w, v in pro_woche.items() if w < woche]
    rekord = " 🏆 *Wochenrekord!*" if frueher and summe > max(frueher) else ""
    zeilen.append(f"• *{zahl(summe)} Bier* diese Woche{vergleich}{rekord}")

    # Zählerstand und Fortschritt
    stand = int(diese[-1]["nummer_korr"])
    prozent = f"{stand / ZIEL * 100:.1f}".replace(".", ",")
    zeilen.append(f"• Zählerstand: *{zahl(stand)}* – noch {zahl(ZIEL - stand)} bis zur "
                  f"Viertelmillion ({prozent} %)")

    # Top 3
    pro_person = Counter()
    for p in diese:
        pro_person[p["person"]] += int(p["biere_gezaehlt"])
    top = pro_person.most_common(3)
    zeilen.append("• Top 3: " + ", ".join(f"{MEDAILLEN[i]} {n} ({v})" for i, (n, v) in enumerate(top)))

    # Ewige Bestenliste seit dem Start (bis Ende dieser Woche)
    ewig = Counter()
    for p in posts:
        if p["woche"] <= woche:
            ewig[p["person"]] += int(p["biere_gezaehlt"])
    zeilen.append("• Ewige Bestenliste: " + ", ".join(
        f"{MEDAILLEN[i]} {n} ({zahl(v)})" for i, (n, v) in enumerate(ewig.most_common(3))))

    # Aufsteiger: größtes Plus gegenüber der Vorwoche
    vor = Counter()
    vorwoche_key = (montag - timedelta(days=7)).isoformat()
    for p in posts:
        if p["woche"] == vorwoche_key:
            vor[p["person"]] += int(p["biere_gezaehlt"])
    plus = {n: v - vor[n] for n, v in pro_person.items()}
    if plus:
        n, d = max(plus.items(), key=lambda x: (x[1], pro_person[x[0]]))
        if d > 0:
            zeilen.append(f"• 📈 Aufsteiger der Woche: {n} ({vor[n]} → {pro_person[n]}, +{d})")

    # Serie: an den meisten verschiedenen Abenden dabei
    abende = defaultdict(set)
    for p in diese:
        abende[p["person"]].add(p["partytag"])
    am_meisten = max(len(t) for t in abende.values())
    if am_meisten > 1:
        namen = sorted(n for n, t in abende.items() if len(t) == am_meisten)
        zeilen.append(f"• 🔥 Serie: {', '.join(namen)} – an {am_meisten} von 7 Abenden dabei")

    # Stärkster Abend
    pro_tag = Counter()
    label = {}
    for p in diese:
        pro_tag[p["partytag"]] += int(p["biere_gezaehlt"])
        label[p["partytag"]] = p["tag_label"]
    tag, menge = pro_tag.most_common(1)[0]
    zeilen.append(f"• Stärkster Abend: {label[tag]} mit {zahl(menge)} Bier")

    # Wer war dabei, wer ist neu
    leute = set(pro_person)
    vorher_dabei = {p["person"] for p in posts if p["woche"] < woche}
    neu = sorted(leute - vorher_dabei)
    zeile = f"• 👥 {len(leute)} Leute haben mitgetrunken"
    if neu:
        zeile += f" – neu dabei: {', '.join(neu)} 👋"
    zeilen.append(zeile)

    # Meilensteine (jede volle 500), mit dem Post, der sie geknackt hat
    davor = [p for p in posts if p["woche"] < woche]
    alt = int(davor[-1]["nummer_korr"]) if davor else 0
    for p in diese:
        neu_stand = int(p["nummer_korr"])
        m = (alt // MEILENSTEIN_ALLE + 1) * MEILENSTEIN_ALLE
        while alt < m <= neu_stand:
            zeilen.append(f"• 🎯 Bier Nr. {zahl(m)} ging an {p['person']} ({p['tag_label'][:2]} {uhrzeit(p)} Uhr)")
            m += MEILENSTEIN_ALLE
        alt = max(alt, neu_stand)

    # Hochrechnung aus den letzten 4 Wochen
    letzte4 = [pro_woche[(montag - timedelta(days=7 * i)).isoformat()] for i in range(4)]
    tempo = sum(letzte4) / 4
    if tempo > 0:
        wochen = (ZIEL - stand) / tempo
        ankunft = sonntag + timedelta(weeks=wochen)
        zeilen.append(f"• ⏳ Bei dem Tempo (Ø {zahl(round(tempo))} pro Woche) ist die Viertelmillion "
                      f"im Jahr {ankunft.year} voll. Da geht noch was!")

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
