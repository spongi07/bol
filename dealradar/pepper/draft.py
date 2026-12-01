"""Turn a deal into the fields of Pepper's "Aanbieding plaatsen" form.

The form asks, in this order: link; title (max 140); deal price; lowest price
elsewhere; discount code; online/offline (+ locations); up to 8 images;
"why is this worth sharing" in your own words; start/end date; one category.

The description is deliberately only a skeleton with facts: Pepper rejects
copied marketing text and wants your own words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from dealradar.models import Deal

AMS = ZoneInfo("Europe/Amsterdam")
TITLE_MAX = 140

PEPPER_CATEGORIES = [
    "Elektronica",
    "Gaming",
    "Boodschappen",
    "Mode & Accessoires",
    "Beauty & Gezondheid",
    "Reizen",
    "Familie & Kinderen",
    "Home & Living",
    "Tuin & Doe-het-zelf",
    "Auto & Motor",
    "Cultuur & Vrije Tijd",
    "Sport & Outdoor",
    "Telecom & Internet",
    "Geldzaken & Verzekeringen",
    "Services & Contracten",
]

# Ordered rules; the first match wins. They are tried on the shop's category path
# first (e.g. Lidl "Assortiment/Sport en hobby/Autotoebehoren/..."), and only when
# nothing matches there, on the product title. Specific rules come before broad
# ones: "Autotoebehoren" sits under "Sport en hobby", "Kindermode" under "Mode".
CATEGORY_RULES: list[tuple[str, str]] = [
    (r"cosmetica|mooi & gezond|verzorging|gezondheid|beauty|parfum|perfumery|\bhealth|wellness|scheer",
     "Beauty & Gezondheid"),
    (r"\bgaming\b|videogame|playstation|xbox|nintendo|\bconsoles?\b", "Gaming"),
    (r"autotoebehoren|\bauto\b|\bmotor\b", "Auto & Motor"),
    (r"telecom|telefo|smartphone|tablet|\bmobile?\b|router|navigatie", "Telecom & Internet"),
    (r"multimedia|elektronica|computer|laptop|\btv\b|audio|beeld & geluid|\bsound|camera|foto & video|"
     r"smart home|koptelefoon|printer", "Elektronica"),
    (r"boeken|\bboek\b|\bfilm|muziek|entertainment|naaien|schilderen|tekenen|naaimachine|reading",
     "Cultuur & Vrije Tijd"),
    (r"koffer|\breis", "Reizen"),
    (r"\bmode\b|kleding|schoenen|fashion|sieraden|tassen", "Mode & Accessoires"),
    (r"kinderwereld|\bbaby|speelgoed|\btoys\b|kinder", "Familie & Kinderen"),
    (r"\btuin|klussen|gereedschap|garage|werkplaats|bouwen|renoveren|\bdiy\b|doe-het-zelf|\baccu|"
     r"barbecue|\bbbq\b|grill|planten|bloemen|sanitair", "Tuin & Doe-het-zelf"),
    (r"sport|fitness|outdoor|kamperen|camping|fiets|scooter|hardlopen|wintersport|watersport",
     "Sport & Outdoor"),
    (r"\bfood\b|f\+v|\bwijn|levensmiddelen|\beten\b|drinken|supermar|voorraadkast|groente|fruit|vlees|"
     r"zuivel|bakkerij|snoep|snack|dranken|diepvries", "Boodschappen"),
    (r"keuken|huishoud|wonen|slapen|beddengoed|\bwoon|lamp|verlichting|meubel|badkamer|kitchen|"
     r"household|interior", "Home & Living"),
]


def pepper_category(deal: Deal) -> str:
    for text in (deal.category_path, deal.title):
        for pattern, category in CATEGORY_RULES:
            if text and re.search(pattern, text, re.IGNORECASE):
                return category
    return "Home & Living"


def euro(value: float | None) -> str:
    if value is None:
        return ""
    text = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return text[:-3] if text.endswith(",00") else text


def _local_date(dt: datetime | None) -> str:
    return dt.astimezone(AMS).strftime("%d-%m-%Y") if dt else ""


def _clean_title(title: str) -> str:
    return " ".join(title.replace("®", "").replace("™", "").replace("»", "").replace("«", "").split())


def _brand_case(brand: str) -> str:
    """PHILIPS -> Philips, PARKSIDE PERFORMANCE -> Parkside Performance; keep JBL, LOL SURPRISE!."""
    return " ".join(
        w.capitalize() if w.isalpha() and w.isupper() and len(w) >= 5 else w for w in brand.split(" ")
    )


def make_title(deal: Deal) -> str:
    name = _clean_title(deal.title)
    brand = _clean_title(deal.brand or "")
    if brand and not name.lower().startswith(brand.lower()):
        name = f"{_brand_case(brand)} {name}"
    elif brand:
        name = _brand_case(brand) + name[len(brand):]
    else:
        first, _, rest = name.partition(" ")
        name = f"{_brand_case(first)} {rest}".strip()
    suffix = f" voor €{euro(deal.price)} @ {deal.merchant}"
    if len(name) + len(suffix) > TITLE_MAX:
        name = name[: TITLE_MAX - len(suffix) - 1].rsplit(" ", 1)[0] + "…"
    return name + suffix


@dataclass
class PepperDraft:
    key: str
    link: str
    title: str
    price: str
    lowest_price_elsewhere: str
    discount_code: str
    availability: str  # Online / Offline
    locations: str
    images: list[str]
    description: str
    start_date: str
    end_date: str
    category: str
    price_check_links: dict[str, str] = field(default_factory=dict)
    facts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def make_draft(deal: Deal) -> PepperDraft:
    warnings: list[str] = []
    availability = "Online" if deal.online else "Offline"
    locations = "" if deal.online else "Landelijk"

    lines = ["[Schrijf hier in je eigen woorden waarom dit een goede deal is.]", ""]
    price_line = f"Prijs bij {deal.merchant}: €{euro(deal.price)}"
    if deal.old_price:
        label = "adviesprijs" if deal.old_price_is_recommended else "was"
        pct = f", -{deal.discount_pct:.0f}%" if deal.discount_pct else ""
        price_line += f" ({label} €{euro(deal.old_price)}{pct})"
    lines.append(price_line)
    if deal.end:
        lines.append(f"Geldig t/m {_local_date(deal.end)}")
    where = []
    if deal.online:
        where.append("online")
    if deal.in_store:
        where.append("in de winkel")
    if where:
        lines.append("Verkrijgbaar: " + " en ".join(where))
    lines += ["", "Prijsvergelijking: [laagste prijs elders + waar]"]

    if deal.old_price_is_recommended:
        warnings.append(
            "De oude prijs is een adviesprijs, geen eerdere verkoopprijs. Pepper-gebruikers stemmen "
            "zulke 'kortingen' vaak koud: vergelijk eerst met andere winkels."
        )
    if not deal.old_price:
        warnings.append("Geen eerdere prijs bekend: controleer of dit echt een aanbieding is.")
    if deal.end and deal.end < datetime.now(deal.end.tzinfo):
        warnings.append("Deze aanbieding is al afgelopen.")

    search = quote_plus(_clean_title(f"{deal.brand or ''} {deal.title}"))
    links = {
        "Tweakers Pricewatch": f"https://tweakers.net/zoeken/?keyword={search}",
        "Kieskeurig": f"https://www.kieskeurig.nl/search?q={search}",
        "Google Shopping": f"https://www.google.com/search?tbm=shop&q={search}",
    }
    return PepperDraft(
        key=deal.key,
        link=deal.url,
        title=make_title(deal),
        price=euro(deal.price),
        lowest_price_elsewhere="",
        discount_code="",
        availability=availability,
        locations=locations,
        images=deal.images[:8],
        description="\n".join(lines),
        start_date=_local_date(deal.start),
        end_date=_local_date(deal.end),
        category=pepper_category(deal),
        price_check_links=links,
        facts=deal.keyfacts,
        warnings=warnings,
    )
