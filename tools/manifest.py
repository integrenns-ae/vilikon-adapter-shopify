"""Write MODULE.json (German) and vilikon/en/MODULE.json (English) from one description, so both always match."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S, INT, N, B = {"type": "string"}, {"type": "integer"}, {"type": "number"}, {"type": "boolean"}


def choice(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}


def rows(**fields: dict) -> dict:
    return {"type": "array", "items": {"type": "object", "properties": fields}}


RIGHTS = [
    ("orders", True, ("Shopify-Bestellungen einsehen", "View Shopify orders"),
     ("Darf Bestellungen, Lieferadressen und die Packliste ansehen.", "May view orders, shipping addresses and the picking list.")),
    ("ship", True, ("Shopify-Versand melden", "Report Shopify shipments"),
     ("Darf vorschlagen, Bestellungen als versendet zu melden, Sendungsnummern einzutragen und den Inhalt von Paketen zu hinterlegen; jede Änderung erst nach Freigabe.",
      "May propose to mark orders as shipped, enter tracking numbers and record the contents of bundles; each change only after approval.")),
    ("stock", False, ("Shopify-Bestand einsehen", "View Shopify stock"),
     ("Darf Artikel und Bestände ansehen.", "May view articles and stock.")),
    ("edit_stock", True, ("Shopify-Bestand ändern", "Change Shopify stock"),
     ("Darf Bestandsänderungen vorschlagen; jede erst nach Freigabe.", "May propose stock changes; each only after approval.")),
    ("reports", True, ("Shopify-Umsätze auswerten", "Shopify revenue reports"),
     ("Darf Umsätze, Steuern, Erstattungen und Gebühren auswerten und mit der Buchhaltung abgleichen.",
      "May evaluate revenue, taxes, refunds and fees and compare them with the bookkeeping.")),
    ("marketing", True, ("Shopify-Marketing", "Shopify marketing"),
     ("Darf Produkttexte und Rabattcodes vorschlagen (jede Änderung erst nach Freigabe) und Entwürfe für Aktionen ablegen.",
      "May propose product texts and discount codes (each change only after approval) and keep drafts for campaigns.")),
]  # fmt: skip

# name, right, method, path, approval, parameters, required, (German, English)
FUNCTIONS = [
    ("shop_info", "stock", "GET", "ki/shop", False, {}, [],
     ("Zeigt den Shop: Name, Währung, Zeitzone, Standorte und Berechtigungen, die der App fehlen.",
      "Shows the store: name, currency, time zone, locations and permissions the app lacks.")),
    ("list_orders", "orders", "GET", "ki/orders", False, {"state": choice("open", "unpaid", "all"), "search": S, "limit": INT}, [],
     ("Zeigt Bestellungen, neueste zuerst. state: open (noch nicht ganz versendet), unpaid oder all.",
      "Shows orders, newest first. state: open (not completely shipped), unpaid or all.")),
    ("get_order", "orders", "GET", "ki/orders/{order}", False, {"order": S, "address": B}, ["order"],
     ("Zeigt eine Bestellung mit Artikeln und Sendungen. order ist die Bestellnummer ohne #. address holt Name und Lieferadresse dazu, nur wenn sie gebraucht werden.",
      "Shows an order with articles and shipments. order is the order number without #. address adds name and shipping address, only when needed.")),
    ("picking_list", "orders", "GET", "ki/picking-list", False, {"location": S, "paid_only": B}, [],
     ("Packliste: alles, was jetzt gepackt werden kann, zusammengezählt je Artikel (Pakete in ihre Einzelartikel aufgelöst) und je Bestellung. text ist druckfertig.",
      "Picking list: everything that can be packed now, added up per article (bundles broken into their single articles) and per order. text is ready to print.")),
    ("list_bundles", "orders", "GET", "ki/bundles", False, {}, [],
     ("Zeigt, welcher Inhalt für Pakete hinterlegt ist.", "Shows which contents are recorded for bundles.")),
    ("set_bundle", "ship", "PUT", "ki/bundles", True,
     {"item": S, "parts": rows(quantity=N, unit=S, name=S, sku=S)}, ["item", "parts"],
     ("Hinterlegt den Inhalt eines Pakets und ersetzt den bisherigen. item: Artikelnummer oder id des Pakets. Je Teil quantity und sku (eigener Artikel) oder name, unit nur bei Gewicht oder Maß (z. B. kg). Leere Liste entfernt den Inhalt.",
      "Records the contents of a bundle and replaces the previous ones. item: article number or id of the bundle. Each part has quantity and sku (an article of its own) or name, unit only for weight or measure (e.g. kg). An empty list removes the contents.")),
    ("ship_order", "ship", "POST", "ki/orders/{order}/ship", True,
     {"order": S, "tracking_number": S, "carrier": S, "tracking_url": S, "items": rows(sku=S, quantity=INT), "location": S,
      "notify_customer": B, "allow_unpaid": B}, ["order"],
     ("Meldet eine Bestellung als versendet, mit items nur einen Teil. notify_customer: Shopify schickt dem Kunden die Versand-Mail. allow_unpaid nur, wenn eine unbezahlte Bestellung bewusst rausgeht.",
      "Marks an order as shipped, with items only a part of it. notify_customer: Shopify sends the customer the shipping e-mail. allow_unpaid only if an unpaid order goes out on purpose.")),
    ("set_tracking", "ship", "PUT", "ki/orders/{order}/tracking", True,
     {"order": S, "tracking_number": S, "carrier": S, "tracking_url": S, "shipment": S, "notify_customer": B},
     ["order", "tracking_number"],
     ("Trägt die Sendungsnummer einer schon gemeldeten Sendung nach oder korrigiert sie. shipment nur bei mehreren Sendungen.",
      "Adds or corrects the tracking number of a shipment already reported. shipment only if there are several.")),
    ("list_stock", "stock", "GET", "ki/stock", False, {"search": S, "at_most": INT, "limit": INT}, [],
     ("Zeigt Artikel mit Bestand je Standort. at_most behält nur Artikel, von denen höchstens so viele verfügbar sind.",
      "Shows articles with stock per location. at_most keeps only articles with that many or fewer available.")),
    ("set_stock", "edit_stock", "PUT", "ki/stock", True,
     {"item": S, "quantity": INT, "location": S, "kind": choice("on_hand", "available"), "expected": INT},
     ["item", "quantity", "expected"],
     ("Setzt den Bestand nach einer Zählung. kind: on_hand (alles im Regal, Vorgabe) oder available. expected ist der bisherige Bestand; stimmt er bei der Freigabe nicht mehr, ändert sich nichts.",
      "Sets the stock after a count. kind: on_hand (everything on the shelf, default) or available. expected is the stock so far; if it no longer holds at the approval, nothing changes.")),
    ("adjust_stock", "edit_stock", "POST", "ki/stock/adjust", True,
     {"item": S, "change": INT, "location": S,
      "reason": choice("correction", "received", "restock", "damaged", "shrinkage", "promotion", "quality_control")},
     ["item", "change"],
     ("Bucht Zugang oder Abgang (negativ), z. B. 24 bei einer Lieferung mit reason received.",
      "Books goods in or out (negative), e.g. 24 for a delivery with reason received.")),
    ("sales_report", "reports", "GET", "ki/reports/sales", False,
     {"start": S, "end": S, "group": choice("product", "part", "day", "week", "month")}, [],
     ("Umsatz von start bis end (JJJJ-MM-TT, ohne Angabe die letzten 30 Tage) nach product, day, week oder month. part zählt nur Mengen, Pakete aufgelöst.",
      "Revenue from start to end (YYYY-MM-DD, by default the last 30 days) by product, day, week or month. part counts quantities only, bundles broken up.")),
    ("accounting_report", "reports", "GET", "ki/reports/accounting", False, {"start": S, "end": S, "details": B}, [],
     ("Zahlen für die Buchhaltung: Verkäufe und Erstattungen je Bestellung, Netto und Steuer je Steuersatz, Zahlungsgebühren. details=false zeigt nur die Summen.",
      "Figures for the bookkeeping: sales and refunds per order, net and tax per tax rate, payment fees. details=false shows the totals only.")),
    ("reconcile", "reports", "POST", "ki/reports/reconcile", False,
     {"start": S, "end": S, "bookings": rows(reference=S, amount=N)}, ["start", "end", "bookings"],
     ("Gleicht den Shop mit der Buchhaltung ab. bookings: je Rechnung oder Beleg reference (Text mit der Bestellnummer) und amount (brutto, Erstattungen negativ). Zeigt, was fehlt oder abweicht; ändert nichts.",
      "Compares the store with the bookkeeping. bookings: per invoice or voucher reference (text with the order number) and amount (gross, refunds negative). Shows what is missing or differs; changes nothing.")),
    ("list_products", "marketing", "GET", "ki/products", False, {"search": S, "limit": INT}, [],
     ("Zeigt Produkte mit Stand, Preis und Schlagwörtern.", "Shows products with state, price and tags.")),
    ("get_product", "marketing", "GET", "ki/products/{product}", False, {"product": S}, ["product"],
     ("Zeigt ein Produkt mit allen Texten. before_last_change ist der Stand vor der letzten Änderung von hier aus.",
      "Shows a product with all texts. before_last_change is the version before the last change made from here.")),
    ("update_product", "marketing", "PUT", "ki/products/{product}", True,
     {"product": S, "title": S, "description_html": S, "seo_title": S, "seo_description": S, "tags": {"type": "array", "items": S}},
     ["product"],
     ("Ändert Texte eines Produkts; was nicht genannt ist, bleibt. tags ersetzt die ganze Liste.",
      "Changes the texts of a product; what is not named stays. tags replaces the whole list.")),
    ("list_discounts", "marketing", "GET", "ki/discounts", False, {"limit": INT}, [],
     ("Zeigt Rabatte mit Codes, Laufzeit und Einlösungen, neueste zuerst.", "Shows discounts with codes, period and uses, newest first.")),
    ("create_discount", "marketing", "POST", "ki/discounts", True,
     {"code": S, "percent": N, "amount": N, "start": S, "end": S, "title": S, "products": {"type": "array", "items": S},
      "minimum_order": N, "usage_limit": INT, "once_per_customer": B}, ["code", "end"],
     ("Legt einen Rabattcode an: entweder percent oder amount, bis einschließlich end (JJJJ-MM-TT). products: ids, ohne Angabe alle. once_per_customer gilt, wenn nichts anderes dasteht.",
      "Sets up a discount code: either percent or amount, up to and including end (YYYY-MM-DD). products: ids, by default all. once_per_customer applies unless stated otherwise.")),
    ("end_discount", "marketing", "POST", "ki/discounts/{discount}/end", True, {"discount": S}, ["discount"],
     ("Beendet einen Rabattcode sofort. discount ist die id aus list_discounts.", "Ends a discount code right away. discount is the id from list_discounts.")),
    ("list_campaigns", "marketing", "GET", "ki/campaigns", False, {}, [],
     ("Zeigt die Entwürfe für Kundenaktionen.", "Shows the drafts for customer campaigns.")),
    ("save_campaign", "marketing", "POST", "ki/campaigns", False,
     {"id": S, "channel": choice("newsletter", "social", "blog", "shop", "print"), "title": S, "subject": S, "text": S, "discount_code": S},
     ["text"],
     ("Legt den Entwurf einer Kundenaktion ab, mit id eine neue Fassung. Verschickt wird nichts.",
      "Keeps the draft of a customer campaign, with id a new version. Nothing is sent.")),
]  # fmt: skip

EVENTS = [
    ("low_stock", ("Bestand knapp", "Low stock"),
     ("Artikel sind neu auf oder unter dem Meldebestand.", "Articles have newly reached the reorder level or fallen below it.")),
    ("overdue_orders", ("Versand überfällig", "Shipping overdue"),
     ("Bezahlte Bestellungen warten länger als eingestellt.", "Paid orders have been waiting longer than set.")),
]  # fmt: skip

SETTINGS = [
    ({"name": "SHOPIFY_PAID_ONLY", "art": "schalter", "vorgabe": True},
     ("Nur bezahlte Bestellungen packen", "Pack paid orders only"),
     ("Aus: Auch offene Rechnungen und Nachnahme stehen auf der Packliste.", "Off: open invoices and cash on delivery are on the picking list as well.")),
    ({"name": "SHOPIFY_LOCATION", "art": "text", "vorgabe": ""},
     ("Standort", "Location"),
     ("Name wie in Shopify. Leer lassen, wenn es nur ein Lager gibt.", "Name as in Shopify. Leave empty if there is only one warehouse.")),
    ({"name": "SHOPIFY_LOW_STOCK", "art": "zahl", "vorgabe": 0, "min": 0, "max": 10000},
     ("Meldebestand", "Reorder level"),
     ("Meldet Artikel, sobald nur noch so viele verfügbar sind. 0 = aus.", "Reports articles once only this many are available. 0 = off.")),
    ({"name": "SHOPIFY_OVERDUE_DAYS", "art": "zahl", "vorgabe": 0, "min": 0, "max": 60},
     ("Versand überfällig nach Tagen", "Shipping overdue after days"),
     ("Meldet bezahlte Bestellungen, die länger warten. 0 = aus.", "Reports paid orders that wait longer. 0 = off.")),
    ({"name": "SHOPIFY_BUNDLE_WORDS", "art": "text", "vorgabe": "Paket, Box, Set, Bundle"},
     ("Woran man Pakete erkennt", "How to recognise bundles"),
     ("Steht so ein Wort im Artikelnamen und ist kein Inhalt hinterlegt, weist die Packliste darauf hin.",
      "If an article name has such a word and no contents are recorded, the picking list says so.")),
]  # fmt: skip


def manifest(n: int) -> dict:
    return {
        "standard": "vilikon.modul/1",
        "schluessel": "shopify",
        "name": "Shopify",
        "beschreibung": (
            "Bestellungen, Packliste, Bestand, Auswertungen und Marketing des eigenen Shopify-Shops.",
            "Orders, picking list, stock, reports and marketing of your own Shopify store.",
        )[n],
        "menue": {"titel": ("Packliste", "Picking list")[n], "symbol": "ClipboardList"},
        "rechte": [
            {"key": k, "titel": title[n], "beschreibung": text[n], "sensibel": sensitive}
            for k, sensitive, title, text in RIGHTS
        ],
        "funktionen": [
            {
                "name": name,
                "beschreibung": text[n],
                "recht": right,
                "methode": method,
                "pfad": path,
                "parameter": {
                    "type": "object",
                    "properties": properties,
                    **({"required": required} if required else {}),
                },
                **({"freigabe": True} if approval else {}),
            }
            for name, right, method, path, approval, properties, required, text in FUNCTIONS
        ],
        "ereignisse": [{"art": k, "titel": title[n], "beschreibung": text[n]} for k, title, text in EVENTS],
        "ereignisse_intervall_min": 60,
        "karten": [{"titel": ("Packliste", "Picking list")[n], "pfad": "ki/karte"}],
        "einstellungen": [{**s, "titel": title[n], "beschreibung": text[n]} for s, title, text in SETTINGS],
    }


def files() -> dict[Path, str]:
    return {
        ROOT / path: json.dumps(manifest(n), ensure_ascii=False, indent=2) + "\n"
        for n, path in enumerate(("MODULE.json", "vilikon/en/MODULE.json"))
    }


if __name__ == "__main__":
    for path, text in files().items():
        path.write_text(text, encoding="utf-8")
