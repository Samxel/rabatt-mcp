<h1 align="center">🇦🇹 RabATt 🇦🇹</h1>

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

<p align="center"><sub><a href="README.en.md">Read this in English</a></sub></p>

## Highlights

- **Vier Händler, eine Suche**  
  **BILLA, SPAR, HOFER und dm** auf einmal durchsuchen und sehen, **wo etwas am günstigsten ist**, auch pro Kilo oder Liter.

- **Was in Aktion ist und was kommt**  
  Die **aktuellen Aktionen**, die **Flugblätter** und die **kommenden HOFER-Aktionen** samt Preisen.

- **Hat meine Filiale das?**  
  Die **nächsten Filialen** aller Händler und ob sie **ein Produkt lagernd haben**.

## Einrichtung

Drei Wege, such dir einen aus. Bei keinem muss etwas im Hintergrund laufen:
Der Client startet den Server, wenn er ihn braucht.

**Claude Desktop, ohne Terminal.** Lade `rabatt-mcp.mcpb` aus dem
[neuesten Release](https://github.com/Samxel/rabatt-mcp/releases/latest) und
doppelklicke die Datei. Claude Desktop zeigt einen Installationsdialog, fragt
(optional) nach deiner PLZ und richtet die Abhängigkeiten selbst ein. Fertig,
der Rest dieses Abschnitts entfällt.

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

`uv run main.py --stdio` geht auch ohne `pip install`: `main.py` gibt seine
Abhängigkeiten selbst an.

**Dein Zuhause.** Setz `RABATT_NEAR` auf deine PLZ oder deinen Ort (`8020`,
`Graz`), dann nehmen die Filial- und Bestands-Tools den, wenn die KI keinen
Ort nennt.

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

Mit `--scope user` ist er in jedem Projekt verfügbar statt nur im aktuellen.
`claude mcp list` zeigt, ob die Verbindung steht, `claude mcp remove rabatt`
nimmt ihn wieder raus.

### Claude Desktop

Am einfachsten geht es mit der `.mcpb` aus der [Einrichtung](#einrichtung).
Ohne sie öffnest du **Einstellungen > Entwickler > Konfiguration bearbeiten**,
trägst den `rabatt`-Eintrag in `claude_desktop_config.json` ein und startest
Claude Desktop neu:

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

Eigene Connectoren (**Einstellungen > Connectoren**) verbinden sich aus der
Cloud von Anthropic und erreichen daher keinen Server, der nur auf deinem
Rechner läuft. Für claude.ai und die Mobil-Apps musst du den HTTP-Server (siehe
[Selbst starten](#selbst-starten)) über cloudflared, ngrok oder einen Rechner
mit öffentlichem Hostnamen erreichbar machen und diese HTTPS-URL unter
**Einstellungen > Connectoren > Eigenen Connector hinzufügen** eintragen. Dann
kann aber jeder den Server nutzen, der die URL findet, also schalte eine
Authentifizierung davor.

Alle Tools sind als nur lesend markiert, Clients, die das beachten, fragen
also nicht vor jedem Aufruf. In Claude Desktop kannst du außerdem unter
**Einstellungen > Connectoren > rabatt** das Dropdown rechts bei den Tools auf
**Immer erlauben** stellen.

### Cursor, Codex, VS Code und andere Clients mit JSON-Konfiguration

Derselbe Eintrag wie bei Claude Desktop, in der MCP-Konfiguration des Clients.
Clients, die sich mit einer URL verbinden, nehmen stattdessen `"type": "http"`
und `"url": "http://127.0.0.1:8000/mcp"`, mit dem Server wie unten gestartet.

## Selbst starten

Ohne `--stdio` startet der Server über streamable HTTP und zeigt, wo er
lauscht:

```bash
python main.py
```

```
Starting rabatt-mcp server on http://127.0.0.1:8000/mcp
```

Richte deinen Client auf diese URL, z. B. `claude mcp add --transport http
rabatt http://127.0.0.1:8000/mcp`. Host, Port und Pfad stehen oben in
`rabatt/server.py`. Mit pip oder uv installiert, machen der Befehl
`rabatt-mcp` und `python -m rabatt` dasselbe wie `python main.py`.

## Tools

Die Händler heißen `billa`, `spar`, `hofer` und `dm`. Tools mit `chains`
fragen alle vier, wenn der Parameter fehlt. Die `id` eines Treffers gehört zu
seinem Händler und ist das, was `get_product` und `check_availability` nehmen.
`price` und `was_price` sind in EUR, `unit_price` gilt pro 1 `kg`, `l` oder
`stk` (Stück). Ergebnisse kommen als kompaktes JSON, Felder ohne Wert fallen
weg.

<details>
<summary><code>search_products(query, ...)</code>: alle Händler auf einmal durchsuchen</summary>

Durchsucht alle vier Händler (oder `chains`) parallel und liefert pro Händler
einen Eintrag mit `total` und `hits` (`rows` standardmäßig 5, höchstens 20 pro
Händler). Filter: `diet` (`vegan`, `vegetarian`, `organic`, `gluten_free`,
`lactose_free`), `on_sale` und `max_price`. `sort` nimmt `""` (Relevanz),
`"price"` oder `"unit_price"`, Letzteres zum Vergleichen von Packungsgrößen
über Händler hinweg.

Ein Händler ohne den passenden Filter fällt mit einer `note` weg, statt
ungefiltert zu antworten. Wo ein Händler selbst nicht sortieren oder den Preis
begrenzen kann, macht das der Server auf dessen 30 relevantesten Treffern und
sagt das in der `note`. Fällt ein Händler aus (Timeout, Rate-Limit), bleiben
die Antworten der anderen stehen.

</details>

<details>
<summary><code>browse_category(chain, category, ...)</code>: die Produkte einer Kategorie auflisten</summary>

Die Produkte einer Kategorie bei einem Händler, per Code aus
`list_categories`, mit denselben Filtern und Sortierungen wie
`search_products` (`rows` standardmäßig 10, höchstens 20). Der Kategoriepfad
steht einmal oben im Ergebnis.

</details>

<details>
<summary><code>list_categories(query, chain)</code>: Kategorie-Codes nach Namen suchen</summary>

Durchsucht die mitgelieferten Kategoriebäume aller vier Händler (oder eines)
nach einem deutschen Namen irgendwo im Pfad („milch“ findet „Kühlwaren /
Milch“) und liefert jeweils `{chain, code, path}`. Antwortet offline.

</details>

<details>
<summary><code>get_product(chain, product_id)</code>: ein Produkt im Detail</summary>

Preis und Grundpreis, Beschreibung, Zutaten, Allergene, Herkunft, Nährwerte
pro 100 g oder ml (BILLA, SPAR), Lagerhinweis, Kategorie mit Code, ein Bild
und bei BILLA und dm die Produktseite als `url`. dm ergänzt die GTIN und den
Hinweis „nicht erhöht seit“, HOFER sagt, ob es Filialbestand für das Produkt
führt.

</details>

<details>
<summary><code>get_promotions(upcoming=False, leaflets=False, ...)</code>: was in Aktion ist und was kommt</summary>

Ohne Argumente: die aktuellen Aktionen von BILLA und SPAR und die von HOFER,
nach Starttag gruppiert, jeder Tag mit seinen `themes` und `total`. Mit
`upcoming=True`: die HOFER-Aktionen der nächsten Tage mit Preisen und
`available_from`. `leaflets=True` liefert stattdessen die
BILLA- und SPAR-Flugblätter für das Bundesland von `near`, mit Gültigkeit und
Link. dm hat keine Aktionen. `rows` (standardmäßig 10, höchstens 20) zählt
pro Händler, bei HOFER pro Tag.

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
stock"` oder `"no data"`, dm ergänzt die Stückzahl in `pieces`. SPAR weiß nur,
ob eine Filiale ein Produkt führt, und HOFER hat Bestandsdaten nur für
Aktionsware (und sagt das bei allem anderen).

</details>

## Haftungsausschluss

Dies ist ein unabhängiges, inoffizielles Projekt ohne Verbindung zu BILLA,
REWE International, SPAR, HOFER, ALDI SÜD oder dm, und es wird von ihnen
weder unterstützt noch empfohlen. Alle Namen und Marken gehören ihren
jeweiligen Inhabern.

Es wird nur zu Lern- und Forschungszwecken veröffentlicht. Es nutzt
inoffizielle Schnittstellen der Apps und Webshops der Händler, die sich
jederzeit ändern oder wegfallen können. Die Preise sind die
bundesweiten der Händler und können in einer einzelnen Filiale abweichen. Du
bist selbst dafür verantwortlich, wie du es nutzt: Halte dich an die
Nutzungsbedingungen der Händler und geltendes Recht, und überlaste ihre Server
nicht.

## Lizenz

[`MIT LICENSE`](LICENSE). Bereitgestellt ohne jede Gewähr.

<p align="center"><sub><a href="README.en.md">Read this in English</a></sub></p>
