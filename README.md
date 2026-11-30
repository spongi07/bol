# dealradar

Vindt aanbiedingen bij **Lidl** (en straks **bol**), controleert of ze al op **Pepper**
staan, en zet ze klaar als concept in precies de velden van Pepper's formulier
"Aanbieding plaatsen". Daarnaast bouwt het een eenvoudige **affiliate-site** met je eigen
koopgidsen en actuele prijzen.

## Wat het wel en niet doet

| Doet het | Doet het bewust niet |
|---|---|
| Lidl-prijzen, oude prijzen, kortingen en actiedata ophalen | Automatisch posten op Pepper |
| Een eigen index van Pepper-deals bijhouden en dubbele deals herkennen | Affiliatelinks in Pepper-concepten zetten |
| Concepten maken: titel, prijs, afbeeldingen, data, categorie | De beschrijving voor je schrijven: Pepper wil je eigen woorden |
| Een site bouwen met je eigen gidsen en affiliatelinks | Pagina's zonder eigen tekst publiceren |

Waarom die grenzen:

- **Pepper** verbiedt affiliate- en referral-links en zelfpromotie in deals. Daarop volgen
  een waarschuwing, een ban van 1 tot 30 dagen en daarna een permanente ban. Je eerste 5
  deals controleert een moderator. Daarom plaats je zelf, met de gewone winkellink.
- **bol** keurt alleen sites met eigen content goed: reviews, vergelijkingen en koopgidsen.
  Een site met alleen links of alleen een productfeed wordt afgewezen. Affiliatelinks mogen
  alleen op kanalen die in je bol-account zijn aangemeld.
- **robots.txt** wordt gevolgd. Pepper sluit `/search` uit voor bots, dus de dubbelcheck
  gebruikt RSS, groepspagina's en winkelpagina's. Lidl sluit `?offset=` uit, dus per
  categorie wordt alleen de eerste pagina (48 producten) gelezen.

## Installeren

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp config.example.toml config.toml                  # optioneel
```

## Gebruik

```bash
dealradar scan            # producten en prijzen ophalen (Lidl; bol zodra ingesteld)
dealradar pepper-sync     # Pepper-index bijwerken
dealradar drafts          # out/review.html maken
dealradar run             # alles achter elkaar, plus de site als content/ bestaat
```

Open daarna `out/review.html`. Elke deal heeft een kaart met:

- **Status van de dubbelcheck**:
  - groen: niet gevonden op Pepper;
  - oranje: lijkt op een bestaande deal, controleer even via de link;
  - rood (ingeklapt onderaan): waarschijnlijk al geplaatst.
- **De Pepper-velden in volgorde**, elk met een kopieerknop: link, titel (max. 140 tekens),
  prijs, laagste prijs elders, kortingscode, online/offline, afbeeldingen (via URL),
  beschrijving, start- en einddatum en categorie.
- **Waarschuwingen**, bijvoorbeeld als de "oude prijs" alleen een adviesprijs is.
  Pepper-gebruikers stemmen zulke deals vaak koud.

Na het plaatsen markeer je de deal, zodat hij niet meer terugkomt:

```bash
dealradar mark lidl:100407011 posted --url https://nl.pepper.com/aanbiedingen/...
dealradar mark lidl:100399203 skipped
```

Een los product controleren:

```bash
dealradar check "Philips airfryer NA229/00" --price 49.99
```

Exitcode `2` betekent "waarschijnlijk dubbel"; dat is handig in scripts.

### Hoe de dubbelcheck werkt

Titels worden genormaliseerd: geen prijzen, eenheden, stopwoorden of "@ Lidl". Daarna
worden ze vergeleken met een cosinusmaat waarin **zeldzame woorden zwaarder tellen**.
"Klopboormachine" of een modelnummer zegt veel, "Parkside" of "accu" weinig. Een gedeeld
modelnummer, dezelfde winkel en een vergelijkbare prijs verhogen de score. Een andere
winkel of een heel andere prijs verlagen hem. Deals ouder dan 60 dagen tellen niet mee.

De index groeit alleen zolang `pepper-sync` regelmatig draait. Pepper's RSS-feed toont de
nieuwste ~30 deals, wat meestal een paar uur beslaat. Draai de sync dus minstens elke 2 à 3 uur.

## Automatisch laten draaien

**GitHub Actions** (`.github/workflows/dealradar.yml`): draait elke 3 uur `dealradar run`.
De database blijft bewaard in de Actions-cache. `review.html` en de site komen als
downloadbare *artifacts* bij elke run. Geheimen zet je onder *Settings → Secrets and
variables → Actions*.

Let op: bij een privérepo tellen de minuten mee voor je gratis tegoed (2.000 min/maand);
een run duurt een paar minuten. Lidl of Pepper kunnen verkeer van datacenters ooit gaan
blokkeren.

**Op je eigen computer** (cron, elke 3 uur):

```bash
crontab -e
```

Voeg in de editor die opent deze regel toe (pas het pad aan):

```
17 */3 * * * cd /pad/naar/bol && .venv/bin/dealradar run >> data/run.log 2>&1
```

## bol koppelen (zodra je account is goedgekeurd)

1. Zet eerst je site online met een paar echte koopgidsen. Zonder eigen content keurt bol
   je aanmelding af.
2. Meld je aan op `partner.bol.com` (aanmelden als affiliate) en voeg je site toe. Je
   krijgt een **SiteID**.
3. In je account onder *Account → Open API* maak je een **Client ID/Secret** aan, en
   onder *Productfeed* een **FTP-gebruiker**. Zet het IP van je server op de whitelist.
4. Zet de gegevens als omgevingsvariabelen of GitHub Secrets:

| Variabele | Waarvoor |
|---|---|
| `BOL_SITE_ID` | affiliatelinks (`dealradar bol-link <url>`) |
| `BOL_FTP_USER` / `BOL_FTP_PASSWORD` | productfeed, elke 2 uur vernieuwd |
| `BOL_CLIENT_ID` / `BOL_CLIENT_SECRET` | Marketing Catalog API v1 (max. 1.200 verzoeken/uur) |

5. Kies feedgroepen in `config.toml` onder `[bol] feed_groups`. Er zijn 26 groepen, onder
   andere `kitchen-household`, `sda`, `computer`, `toys`, `sports`, `health`, `pet` en `diy`.
6. Controleer de kolommen van de feed met `dealradar bol-feed data/feeds/<bestand>`. Pas
   zo nodig `COLUMN_CANDIDATES` aan in `dealradar/sources/bol.py`; de kolomnamen zijn
   niet openbaar gedocumenteerd.

Commissie bij bol is 4–8% per categorie, over de prijs zonder btw. Dealsites vallen onder
een apart tarief van 2%. Op knoppen staat "Bekijk op bol"; woorden als "korting" of
"aanbieding" op knoppen zijn niet toegestaan.

## Lidl-affiliate

Lidl Nederland heeft een partnerprogramma via **TradeTracker**. Na goedkeuring zet je je
deeplink-sjabloon in `LIDL_DEEPLINK_TEMPLATE`, bijvoorbeeld:

```
https://tc.tradetracker.net/?c=CAMPAGNE&m=12&a=JOUW_SITE_ID&r={subid}&u={path}
```

`{path}` is het pad van de productpagina, `{url}` de volledige URL en `{subid}` de naam van
de gids. Zonder sjabloon linkt de site gewoon naar Lidl.

## Je site schrijven

Gidsen staan in `content/*.md`; zie `content/voorbeeld-airfryers-onder-60-euro.md`.
Productblokken met de actuele prijs voeg je in met:

```
[[product lidl:100407011]]
```

`dealradar site` bouwt de site in `site/`. Elke pagina meldt dat er affiliatelinks in
staan. Links krijgen `rel="sponsored"`. Bij een verlopen actie toont het blok geen oude
prijs meer.

## Beperkingen

- **Lidl**: per categorie alleen de eerste 48 producten. In-store-aanbiedingen uit de
  folder staan niet altijd in de online categorieën.
- **Pepper**: de index kent alleen deals die de sync heeft gezien. De Pepper-site zelf
  waarschuwt ook nog als je een link plakt die al geplaatst is.
- **Dubbelcheck**: is een inschatting op basis van tekst. Twee varianten van hetzelfde
  merk ("met accu" en "zonder accu") kunnen als "controleer even" verschijnen.
- **Laagste prijs elders**: vul je zelf in. De kaart linkt naar Tweakers Pricewatch,
  Kieskeurig en Google Shopping.

## Ontwikkelen

```bash
pytest -q
```
