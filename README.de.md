<h1 align="center">🇦🇹 RabATt 🇦🇹</h1>

<p align="center"><sub>Aus derselben Reihe: <a href="https://github.com/Samxel/geizhals-mcp">geizhals-mcp</a> · <a href="https://github.com/Samxel/kleinanzeigen-mcp">kleinanzeigen-mcp</a> · <a href="https://github.com/Samxel/willhaben-mcp">willhaben-mcp</a></sub></p>

<p align="center">Ein MCP-Server, mit dem eine KI Preise und Aktionen bei <b>BILLA, SPAR, HOFER und dm</b> in Österreich vergleichen kann.</p>

<p align="center">
  <a href="#highlights">Highlights</a> ·
  <a href="#einrichtung">Einrichtung</a> ·
  <a href="#in-claude-einbinden-und-andere-mcp-clients">In Claude einbinden</a> ·
  <a href="#selbst-starten">Starten</a> ·
  <a href="#tools">Tools</a> ·
  <a href="#haftungsausschluss">Haftungsausschluss</a> ·
  <a href="#lizenz">Lizenz</a>
</p>

<p align="center"><sub><a href="README.md">Read this in English</a></sub></p>

## Highlights

- **Vier Händler, eine Suche**  
  **BILLA, SPAR, HOFER und dm** auf einmal durchsuchen und sehen, **wo etwas am günstigsten ist**, auch pro Kilo oder Liter.

- **Was der ganze Einkauf kostet**  
  Eine **Einkaufsliste** übergeben und **den Gesamtpreis pro Händler** bekommen, dazu den günstigsten Händler, der alles hat, und die günstigste Kombination über alle.

- **Was in Aktion ist und was kommt**  
  Die **aktuellen Aktionen**, die **Flugblätter** und die **kommenden HOFER-Aktionen** samt Preisen.

- **Hat meine Filiale das?**  
  Die **nächsten Filialen** aller Händler und ob sie **ein Produkt lagernd haben**.

## Einrichtung

Drei Wege, einer reicht. Bei keinem muss etwas im Hintergrund laufen: Der
Client startet den Server, wenn er ihn braucht.

**Claude Desktop, ohne Terminal.** `rabatt-mcp.mcpb` aus dem
[neuesten Release](https://github.com/Samxel/rabatt-mcp/releases/latest)
herunterladen und doppelklicken. Claude Desktop zeigt einen
Installationsdialog, fragt (optional) nach deiner PLZ und richtet die
Abhängigkeiten selbst ein. Fertig, den Rest dieses Abschnitts kannst du
überspringen.

**Mit [uv](https://docs.astral.sh/uv/), ohne Klonen.** Ein Befehl startet die
aktuelle Version direkt von GitHub:

```bash
uvx --from git+https://github.com/Samxel/rabatt-mcp rabatt-mcp --stdio
```

**Aus einem Klon.** Braucht Python 3.10+.

```bash
git clone https://github.com/Samxel/rabatt-mcp
cd rabatt-mcp
pip install -r requirements.txt
python main.py --stdio
```

`uv run main.py --stdio` geht auch ohne `pip install`: `main.py` bringt die
Liste seiner Abhängigkeiten selbst mit.

**Dein Zuhause.** Setz `RABATT_NEAR` auf deine PLZ oder deinen Ort (`8020`,
`Graz`). Die Filial- und Bestandstools nehmen ihn dann, wenn die KI keinen Ort
nennt.

## In Claude einbinden (und andere MCP-Clients)

### Claude Code

Ein Befehl, keine Konfigurationsdatei:

```bash
claude mcp add rabatt -e RABATT_NEAR=8020 -- uvx --from git+https://github.com/Samxel/rabatt-mcp rabatt-mcp --stdio
```

Aus einem Klon zeigst du stattdessen auf `main.py`:

```bash
claude mcp add rabatt -- python /pfad/zu/rabatt-mcp/main.py --stdio
```

Mit `--scope user` steht der Server in jedem Projekt zur Verfügung, nicht nur
im aktuellen. `claude mcp list` zeigt, ob die Verbindung steht, `claude mcp
remove rabatt` entfernt ihn wieder.

### Claude Desktop

Am einfachsten ist die `.mcpb` aus der [Einrichtung](#einrichtung). Ohne sie
öffnest du **Settings > Developer > Edit Config**, trägst `rabatt` in
`claude_desktop_config.json` ein und startest Claude Desktop neu:

```json
{
  "mcpServers": {
    "rabatt": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Samxel/rabatt-mcp", "rabatt-mcp", "--stdio"],
      "env": { "RABATT_NEAR": "8020" }
    }
  }
}
```

Aus einem Klon nimmst du `"command": "python"` und `"args":
["C:\\pfad\\zu\\rabatt-mcp\\main.py", "--stdio"]` (der volle Pfad zu
`main.py`, unter macOS/Linux mit normalen Schrägstrichen).

Eigene Connectors (**Settings > Connectors**) verbinden sich aus der Cloud von
Anthropic und erreichen deshalb keinen Server, der nur auf deinem Rechner
läuft. Willst du die Tools auch in claude.ai und den Mobil-Apps nutzen, machst
du den HTTP-Server (siehe [Selbst starten](#selbst-starten)) über cloudflared,
ngrok oder einen Rechner mit öffentlichem Hostnamen erreichbar und trägst die
HTTPS-URL unter **Settings > Connectors > Add custom connector** ein. Dann kann
aber jeder, der die URL kennt, den Server nutzen, also stell eine
Authentifizierung davor.

Alle Tools sind als rein lesend markiert. Clients, die das beachten, fragen
deshalb nicht vor jedem Aufruf nach. In Claude Desktop kannst du außerdem unter
**Settings > Connectors > rabatt** das Dropdown rechts bei den Tools auf
**Always allow** stellen.

### Cursor, Codex, VS Code und andere Clients mit JSON-Konfiguration

Derselbe Eintrag wie bei Claude Desktop, in der MCP-Konfiguration des Clients.
Clients, die sich stattdessen mit einer URL verbinden, bekommen `"type":
"http"` und `"url": "http://127.0.0.1:8030/mcp"`, mit dem Server wie unten
gestartet.

## Selbst starten

Ohne `--stdio` startet der Server über Streamable HTTP und zeigt an, wo er
lauscht:

```bash
python main.py
```

```
Starting rabatt-mcp server on http://127.0.0.1:8030/mcp
```

Diese URL trägst du im Client ein, zum Beispiel mit `claude mcp add
--transport http rabatt http://127.0.0.1:8030/mcp`. Host, Port und Pfad stehen
oben in `rabatt/server.py`; der Port unterscheidet sich von geizhals-mcp
(8000), willhaben-mcp (8010) und kleinanzeigen-mcp (8020), damit alle vier
nebeneinander laufen können. Mit pip oder uv installiert, machen der Befehl
`rabatt-mcp` und `python -m rabatt` dasselbe wie `python main.py`.

## Tools

Die Händler heißen `billa`, `spar`, `hofer` und `dm`. Tools mit `chains`
fragen alle vier, wenn der Parameter fehlt. Die `id` eines Treffers gehört zu
seinem Händler und ist das, was `get_product` und `check_availability`
brauchen. `price` und `was_price` sind in EUR, `unit_price` gilt pro 1 `kg`,
`l` oder `stk` (Stück). Geblättert wird pro Händler: `next_offset` sagt, wo
dessen nächste Seite beginnt, `has_more`, ob noch etwas kommt. Ergebnisse kommen
als kompaktes JSON, Felder ohne Wert fallen weg.

<details>
<summary><code>search_products(query, ...)</code>: alle Händler auf einmal durchsuchen</summary>

Durchsucht alle vier Händler (oder `chains`) parallel und liefert pro Händler
einen Eintrag mit `total`, `next_offset`, `has_more` und `hits` (`rows`
standardmäßig 5, höchstens 20 pro Händler). Filter: `diet` (`vegan`,
`vegetarian`, `organic`, `gluten_free`, `lactose_free`), `on_sale` und
`max_price`. `sort` nimmt `""` (Relevanz), `"price"` oder `"unit_price"`,
Letzteres zum Vergleichen von Packungsgrößen über Händler hinweg.

Ein Händler ohne den passenden Filter fällt mit einer `note` weg, statt
ungefiltert zu antworten. Wo ein Händler selbst nicht sortieren oder den Preis
begrenzen kann, macht das der Server auf dessen 60 relevantesten Treffern und
sagt das in der `note`. Fällt ein Händler aus (Timeout, Rate-Limit), bleiben
die Antworten der anderen stehen.

</details>

<details>
<summary><code>compare_basket(items, chains)</code>: was eine Einkaufsliste bei jedem Händler kostet</summary>

Nimmt eine Einkaufsliste mit bis zu 15 Positionen, jede so genau wie eine
Suche (`"vollmilch 1l"`, `"barilla spaghetti"`) und optional mit Menge
(`"2x butter"`). Pro Händler wählt der Server für jede Position das Produkt,
dessen Name am besten passt, in derselben Einheit (l, kg, Stück) wie bei den
meisten Händlern, und unter gleich guten Treffern das günstigste. Ein
Bananenpudding steht also nicht für Bananen, nur weil er billiger ist.

Liefert pro Händler den Gesamtpreis `total`, wie viele Positionen gefunden
wurden (`found`), die fehlenden (`missing`) und die gewählten Produkte
(`items`), jedes mit bis zu zwei Alternativen in `others`, falls die Wahl
danebenliegt. `cheapest` ist der Händler mit dem niedrigsten Gesamtpreis unter
denen, die alles gefunden haben, `cheapest_mix` jede Position beim jeweils
günstigsten Händler. Standardmäßig werden BILLA, SPAR und HOFER gefragt; dm
kommt über `chains` für Drogeriewaren dazu, Lebensmittel führt dm nicht. Jede
Position ist eine Suche pro Händler, eine lange Liste braucht also ein paar
Sekunden.

</details>

<details>
<summary><code>browse_category(chain, category, ...)</code>: die Produkte einer Kategorie auflisten</summary>

Die Produkte einer Kategorie bei einem Händler, per Code aus
`list_categories`, mit denselben Filtern, Sortierungen und demselben Blättern
wie `search_products` (`rows` standardmäßig 10, höchstens 20). Der
Kategoriepfad steht einmal oben im Ergebnis.

</details>

<details>
<summary><code>list_categories(query, chain)</code>: Kategoriecodes nach Namen suchen</summary>

Durchsucht die mitgelieferten Kategoriebäume aller vier Händler (oder eines)
nach einem deutschen Namen. Zuerst zählt der eigene Name einer Kategorie,
„kaffee“ findet also die Kaffeekategorien statt jedes Tees unter „Kaffee, Tee &
Co.“; der ganze Pfad zählt nur, wenn kein Name passt. Liefert `{count, <chain>: [{code,
path}]}`, insgesamt höchstens `limit` Kategorien (standardmäßig 40, höchstens
100). Antwortet ohne Netzwerk.

</details>

<details>
<summary><code>get_product(chain, product_id)</code>: ein Produkt im Detail</summary>

Preis und Grundpreis, eine Beschreibung und ein Bild bei jedem Händler, dazu
je nach Händler:
- **BILLA**: Allergene, Herkunft, Lagerhinweis, Nährwerte, Kategorie mit Code
  und die Produktseite als `url`
- **SPAR**: Zutaten, Allergene, Herkunft, Lagerhinweis und Nährwerte
- **HOFER**: Zutaten, Nährwertangaben, Lagerhinweis, Kategorie mit Code und ob
  es Filialbestand für das Produkt führt
- **dm**: Zutaten, Anwendung, Warnhinweise, Eigenschaften, die GTIN, die
  Kategorie, den Hinweis „nicht erhöht seit“ und die Produktseite als `url`

</details>

<details>
<summary><code>get_promotions(upcoming=False, leaflets=False, ...)</code>: was in Aktion ist und was kommt</summary>

Ohne Argumente: die aktuellen Aktionen von BILLA und SPAR und die von HOFER,
nach Starttag gruppiert, jeder Tag mit seinen `themes` und `total`. Mit
`upcoming=True`: die HOFER-Aktionen der nächsten Tage mit Preisen und
`available_from`. `leaflets=True` liefert stattdessen die BILLA- und
SPAR-Flugblätter für das Bundesland von `near`, mit Gültigkeit und Link. dm hat
keine Aktionen. `rows` (standardmäßig 5, höchstens 20) zählt pro Händler, bei
HOFER pro Tag.

</details>

<details>
<summary><code>find_stores(near, chains, limit=3)</code>: die nächsten Filialen pro Händler</summary>

Die Filialen, die einer österreichischen PLZ oder einem Ort (oder
`RABATT_NEAR`) am nächsten sind, pro Händler, mit `id`, Adresse, Entfernung
in `km` und den heutigen Öffnungszeiten.

</details>

<details>
<summary><code>check_availability(chain, product_id, near=None, store_id=None)</code>: ist es in der Nähe lagernd?</summary>

Prüft die nächsten `limit` Filialen (standardmäßig 5, höchstens 10) oder eine
`store_id` aus `find_stores`. `stock` ist `"in stock"`, `"low"`, `"out of
stock"` oder `"no data"`, bei HOFER steht die rote Ampel für `"low or out of
stock"`; dm ergänzt die Stückzahl in `pieces`. SPAR weiß nur, ob eine Filiale
ein Produkt führt, und HOFER hat Bestandsdaten nur für Aktionsware (und sagt
das bei allem anderen).

</details>

## Haftungsausschluss

Das ist ein unabhängiges, inoffizielles Projekt ohne Verbindung zu BILLA, REWE
International, SPAR, HOFER, ALDI SÜD oder dm; sie unterstützen oder empfehlen
es nicht. Alle Namen und Marken gehören ihren jeweiligen Inhabern.

Es nutzt inoffizielle Schnittstellen der Apps und Webshops der Händler, die
sich jederzeit ändern oder wegfallen können. Die Preise sind die bundesweiten
der Händler und können in einer einzelnen Filiale abweichen. Du bist dafür
verantwortlich, wie du es nutzt: Halte dich an die Nutzungsbedingungen der
Händler sowie an geltendes Recht und überlaste ihre Server nicht.

Falls du Rechteinhaber bist und Bedenken zu diesem Repository hast, eröffne
bitte ein Issue, ich melde mich umgehend.

## Lizenz

[`MIT LICENSE`](LICENSE). Ohne Gewähr.

<p align="center"><sub><a href="README.md">Read this in English</a></sub></p>
