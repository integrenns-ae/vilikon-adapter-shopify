"""Every sentence a person can read, German and English. German is the source; tests keep both complete."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

SENTENCES: dict[str, tuple[str, str]] = {
    # connection
    "not_configured": (
        "Der Zugang zu Shopify ist nicht vollständig: Es fehlen der Shop-Name (….myshopify.com), die Client-ID oder das Secret.",
        "The Shopify access is incomplete: the store name (….myshopify.com), the client ID or the secret is missing.",
    ),
    "unreachable": ("Shopify ist gerade nicht erreichbar.", "Shopify cannot be reached right now."),
    "sign_in_failed": (
        "Shopify lehnt den Zugang ab. Stimmen Client-ID und Secret, und ist die App im Shop installiert?",
        "Shopify rejects the access. Are the client ID and secret right, and is the app installed in the store?",
    ),
    "shop_not_permitted": (
        "Shopify lässt die App nicht in diesen Shop: App und Shop müssen zum selben Shopify-Konto (Organisation) gehören.",
        "Shopify does not let the app into this store: app and store must belong to the same Shopify organization.",
    ),
    "access_denied": (
        "Der App fehlt dafür eine Berechtigung in Shopify. {text}",
        "The app lacks a permission in Shopify for this. {text}",
    ),
    "protected_data": (
        "Shopify gibt Bestelldaten erst frei, wenn in den Einstellungen der App der Zugriff auf geschützte Kundendaten eingeschaltet ist.",
        "Shopify only hands out order data once access to protected customer data is switched on in the app's settings.",
    ),
    "throttled": (
        "Shopify nimmt gerade keine weiteren Abfragen an. Bitte in einer Minute noch einmal versuchen.",
        "Shopify takes no more requests right now. Please try again in a minute.",
    ),
    "shop_not_found": (
        "Unter diesem Namen gibt es bei Shopify keinen Shop. Gebraucht wird der Name vor .myshopify.com.",
        "Shopify knows no store by this name. It has to be the name in front of .myshopify.com.",
    ),
    "shop_locked": ("Der Shop ist bei Shopify gesperrt oder pausiert.", "Shopify has locked or paused the store."),
    "shopify_down": (
        "Shopify antwortet mit einem Fehler ({status}).",
        "Shopify answers with an error ({status}).",
    ),
    "shopify_says": ("Shopify meldet: {text}", "Shopify says: {text}"),
    "unexpected": ("Unerwarteter Fehler im Adapter ({error}).", "Unexpected error in the adapter ({error})."),
    "check_ok": ("Verbunden mit {shop}.", "Connected to {shop}."),
    "check_scopes": (
        "Noch nicht freigeschaltet: {areas}. In der Shopify-App fehlen dafür: {scopes}.",
        "Not switched on yet: {areas}. The Shopify app lacks: {scopes}.",
    ),
    "check_version": (
        "Shopify unterstützt die Schnittstellen-Version {version} nicht mehr; der Adapter braucht eine neue Fassung.",
        "Shopify no longer supports API version {version}; the adapter needs an update.",
    ),
    "area_orders": ("Bestellungen", "orders"),
    "area_shipping": ("Versand melden", "shipping"),
    "area_stock": ("Bestand lesen", "reading stock"),
    "area_stock_changes": ("Bestand ändern", "changing stock"),
    "area_reports": ("Auswertungen", "reports"),
    "area_marketing": ("Produkte und Rabatte lesen", "reading products and discounts"),
    "area_marketing_changes": ("Produkttexte und Rabatte ändern", "changing product texts and discounts"),
    # shared
    "bad_date": ("„{value}“ ist kein Datum. Gebraucht wird JJJJ-MM-TT.", '"{value}" is not a date. Use YYYY-MM-DD.'),
    "period_order": ("Das Ende liegt vor dem Anfang oder in der Vergangenheit.", "The end is before the start or in the past."),
    "period_long": ("Der Zeitraum darf höchstens ein Jahr lang sein.", "The period may be one year at most."),
    "location_unknown": ("Den Standort „{name}“ gibt es nicht. Es gibt: {names}.", 'There is no location "{name}". There are: {names}.'),
    "location_which": ("Welcher Standort? Es gibt: {names}.", "Which location? There are: {names}."),
    "whole_number": ("Die Menge muss eine ganze Zahl sein.", "The quantity must be a whole number."),
    "too_slow": (
        "Das dauert zu lange. Bitte einen kürzeren Zeitraum oder eine engere Suche nehmen.",
        "This takes too long. Please use a shorter period or a narrower search.",
    ),
    # orders and picking list
    "order_state": ("Diesen Filter gibt es nicht. Möglich: {states}.", "There is no such filter. Possible: {states}."),
    "order_missing": ("Es fehlt die Bestellnummer.", "The order number is missing."),
    "order_unknown": (
        "Die Bestellung {order} finde ich nicht. Bestellungen, die älter als 60 Tage sind, zeigt Shopify nur mit dem Recht read_all_orders.",
        "I cannot find order {order}. Shopify only shows orders older than 60 days with the scope read_all_orders.",
    ),
    "address_denied": (
        "Shopify gibt Namen und Adressen nicht frei. Das schaltet der Inhaber in den Einstellungen der App unter „geschützte Kundendaten“ ein.",
        'Shopify does not hand out names and addresses. The owner switches that on in the app\'s settings under "protected customer data".',
    ),
    "address_none": ("Ohne Lieferadresse.", "No shipping address."),
    "held_unpaid": ("noch nicht bezahlt", "not paid yet"),
    "held_status": ("in Shopify zurückgestellt oder für später geplant", "on hold or scheduled for later in Shopify"),
    "bundle_without_recipe": (
        "„{name}“ klingt nach einem Paket, aber der Inhalt ist nicht hinterlegt. Es steht deshalb als ein Artikel in der Liste.",
        '"{name}" sounds like a bundle, but its contents are not recorded. It is listed as one article.',
    ),
    "pick_title": ("Packliste {date}: {count} Bestellungen", "Picking list {date}: {count} orders"),
    "pick_empty": ("Nichts zu packen.", "Nothing to pack."),
    "pick_shelf": ("Aus dem Regal", "From the shelf"),
    "pick_orders": ("Je Bestellung", "Per order"),
    "pick_part_of": ("aus {name}", "from {name}"),
    "pick_pickup": ("Abholung", "pickup"),
    "pick_note": ("Notiz des Kunden", "Customer's note"),
    "pick_held": ("Zurückgestellt", "Held back"),
    "pick_notices": ("Hinweise", "Please note"),
    # bundles
    "bundle_parts": (
        "Der Inhalt ist eine Liste mit höchstens 40 Teilen, je Teil quantity und name oder sku, auf Wunsch unit.",
        "The contents are a list of at most 40 parts, each with quantity and name or sku, and unit if needed.",
    ),
    "bundle_unknown": ("Für „{name}“ ist kein Inhalt hinterlegt.", 'No contents are recorded for "{name}".'),
    "bundle_nested": (
        "„{name}“ ist selbst ein Paket oder Teil eines Pakets. Pakete in Paketen gehen nicht: Bitte die einzelnen Artikel eintragen.",
        '"{name}" is a bundle itself or part of one. Bundles inside bundles do not work: please enter the single articles.',
    ),
    "bundle_preview": ("Inhalt von „{name}“: {parts}.", 'Contents of "{name}": {parts}.'),
    "bundle_saved": ("Gespeichert. „{name}“ enthält jetzt: {parts}.", 'Saved. "{name}" now contains: {parts}.'),
    "bundle_remove_preview": ("Den hinterlegten Inhalt von „{name}“ entfernen.", 'Remove the recorded contents of "{name}".'),
    "bundle_removed": ("Der Inhalt von „{name}“ ist nicht mehr hinterlegt.", 'The contents of "{name}" are no longer recorded.'),
    # shipping
    "ship_nothing": ("An {order} ist nichts mehr zu versenden.", "There is nothing left to ship for {order}."),
    "ship_cancelled": ("{order} ist storniert.", "{order} is cancelled."),
    "ship_unpaid": (
        "{order} ist noch nicht bezahlt. Soll sie trotzdem raus, setze allow_unpaid und schreib das in die Zusammenfassung.",
        "{order} is not paid yet. If it should go out anyway, set allow_unpaid and say so in the summary.",
    ),
    "ship_items": ("items ist eine Liste aus sku und quantity (ganze Zahl).", "items is a list of sku and quantity (whole number)."),
    "ship_too_many": ("Von {sku} ist weniger offen als angegeben.", "Less of {sku} is open than given."),
    "ship_url": ("Der Link zur Sendung muss mit https:// beginnen.", "The tracking link must start with https://."),
    "ship_number": ("Es fehlt die Sendungsnummer.", "The tracking number is missing."),
    "ship_no_tracking": ("keine", "none"),
    "ship_mail": ("Shopify schickt dem Kunden die Versand-Mail.", "Shopify sends the customer the shipping e-mail."),
    "ship_no_mail": ("Der Kunde bekommt keine Mail.", "The customer gets no e-mail."),
    "ship_preview": (
        "{order} als versendet melden: {items}. Sendungsnummer: {tracking}. {mail}",
        "Mark {order} as shipped: {items}. Tracking number: {tracking}. {mail}",
    ),
    "ship_done": (
        "{order} ist als versendet gemeldet: {items}. Sendungsnummer: {tracking}. {mail}",
        "{order} is marked as shipped: {items}. Tracking number: {tracking}. {mail}",
    ),
    "tracking_none": ("Zu {order} gibt es noch keinen Versand.", "There is no shipment for {order} yet."),
    "tracking_which": (
        "{order} hat mehrere Sendungen. Gib shipment an, eine von: {ids}.",
        "{order} has several shipments. Give shipment, one of: {ids}.",
    ),
    "tracking_preview": (
        "Sendungsnummer von {order}: {old} → {new}. {mail}",
        "Tracking number of {order}: {old} → {new}. {mail}",
    ),
    "tracking_done": ("{order} hat jetzt die Sendungsnummer {new}. {mail}", "{order} now has the tracking number {new}. {mail}"),
    # stock
    "article_missing": ("Es fehlt die Artikelnummer.", "The article number is missing."),
    "article_unknown": (
        "Den Artikel „{item}“ finde ich nicht. Gebraucht wird die Artikelnummer (SKU) oder die id aus list_stock.",
        'I cannot find the article "{item}". It takes the article number (SKU) or the id from list_stock.',
    ),
    "article_twice": (
        "Die Artikelnummer „{item}“ gibt es mehrmals. Nimm die id: {names}.",
        'The article number "{item}" exists more than once. Use the id: {names}.',
    ),
    "stock_untracked": ("Für „{name}“ führt Shopify keinen Bestand.", 'Shopify keeps no stock for "{name}".'),
    "stock_not_there": ("„{name}“ wird am Standort {location} nicht geführt.", '"{name}" is not stocked at {location}.'),
    "stock_kind": ("kind muss eines davon sein: {kinds}.", "kind must be one of: {kinds}."),
    "stock_reason": ("reason muss eines davon sein: {reasons}.", "reason must be one of: {reasons}."),
    "stock_expected": (
        "Der Bestand von „{name}“ hat sich geändert: Er steht auf {old}, nicht auf {expected}. Bitte neu vorschlagen.",
        'The stock of "{name}" has changed: it is {old}, not {expected}. Please propose it again.',
    ),
    "stock_changed_meanwhile": (
        "Der Bestand hat sich im selben Moment geändert, es wurde nichts überschrieben. Bitte noch einmal versuchen.",
        "The stock changed at the same moment, nothing was overwritten. Please try again.",
    ),
    "kind_on_hand": ("im Lager", "on hand"),
    "kind_available": ("verfügbar", "available"),
    "stock_same": ("„{name}“ steht in {location} schon auf {new}.", '"{name}" is already at {new} in {location}.'),
    "stock_preview": ("„{name}“, {location}: {kind} {old} → {new}.", '"{name}", {location}: {kind} {old} → {new}.'),
    "stock_done": ("Gesetzt. „{name}“, {location}: {kind} {old} → {new}.", 'Set. "{name}", {location}: {kind} {old} → {new}.'),
    "adjust_preview": (
        "„{name}“, {location}: {change} (verfügbar {old} → {new}).",
        '"{name}", {location}: {change} (available {old} → {new}).',
    ),
    "adjust_done": ("Gebucht. „{name}“, {location}: {change}.", 'Booked. "{name}", {location}: {change}.'),
    # reports
    "report_group": ("group muss eines davon sein: {groups}.", "group must be one of: {groups}."),
    "report_too_many": (
        "Im Zeitraum liegen mehr als {max} Bestellungen. Bitte in kürzere Abschnitte teilen.",
        "The period has more than {max} orders. Please split it into shorter parts.",
    ),
    "report_history": (
        "Unvollständig: Shopify zeigt dieser App nur Bestellungen der letzten 60 Tage. Für mehr braucht sie das Recht read_all_orders.",
        "Incomplete: Shopify only shows this app orders of the last 60 days. For more it needs the scope read_all_orders.",
    ),
    "report_sales_note": (
        "Zählt am Tag der Bestellung, nach Rabatten, ohne Stornos, zurückgegebene Artikel und Versandkosten. refunded ist der ausgezahlte Betrag, auch wenn kein Artikel zurückkam.",
        "Counts on the day of the order, after discounts, without cancellations, returned articles and shipping. refunded is the money paid back, even if no article came back.",
    ),
    "report_accounting_note": (
        "Verkäufe zählen am Tag der Bestellung, Erstattungen am Tag der Auszahlung. Zahlungsgebühren kennt Shopify nur bei Shopify Payments.",
        "Sales count on the day of the order, refunds on the day they were paid back. Shopify only knows the payment fees of Shopify Payments.",
    ),
    "report_other": (
        "„other“ ist der Teil des Rechnungsbetrags, der nicht aus Artikeln und Versand stammt, z. B. Trinkgeld oder nachträgliche Änderungen. Bitte in Shopify nachsehen.",
        '"other" is the part of the total that does not come from articles and shipping, e.g. tips or later edits. Please check it in Shopify.',
    ),
    "report_refund_long": (
        "Die Steuer der Erstattung zu {order} ist unvollständig, sie hat mehr als 50 Positionen.",
        "The tax of the refund for {order} is incomplete, it has more than 50 lines.",
    ),
    "bookings_missing": (
        "bookings ist eine Liste aus reference (Text mit der Bestellnummer) und amount (brutto, Erstattungen negativ).",
        "bookings is a list of reference (text with the order number) and amount (gross, refunds negative).",
    ),
    "refund_not_booked": ("Die Erstattung fehlt in der Buchhaltung.", "The refund is missing in the bookkeeping."),
    "amount_differs": ("Der gebuchte Betrag weicht ab.", "The booked amount differs."),
    # marketing
    "product_unknown": ("Das Produkt {id} finde ich nicht. Die id steht in list_products.", "I cannot find product {id}. list_products shows the id."),
    "product_same": ("An „{name}“ ändert sich damit nichts.", 'This changes nothing about "{name}".'),
    "product_preview": ("„{name}“ ändern:\n{lines}", 'Change "{name}":\n{lines}'),
    "product_done": (
        "„{name}“ ist geändert: {fields}. Der alte Stand steht bei get_product unter before_last_change.",
        '"{name}" is changed: {fields}. get_product shows the old version under before_last_change.',
    ),
    "field_title": ("Titel", "title"),
    "field_description_html": ("Beschreibung", "description"),
    "field_seo_title": ("Suchmaschinen-Titel", "search engine title"),
    "field_seo_description": ("Suchmaschinen-Text", "search engine text"),
    "field_tags": ("Schlagwörter", "tags"),
    "text_long": ("{field}: höchstens {max} Zeichen.", "{field}: {max} characters at most."),
    "title_empty": ("Der Titel darf nicht leer sein.", "The title must not be empty."),
    "tags_list": ("tags ist eine Liste mit höchstens 100 Wörtern.", "tags is a list of at most 100 words."),
    "html_active": ("Skripte und eingebettete Inhalte sind in Produkttexten nicht erlaubt.", "Scripts and embedded content are not allowed in product texts."),
    "html_tag": ("<{tag}> ist in Produkttexten nicht erlaubt.", "<{tag}> is not allowed in product texts."),
    "discount_code": (
        "Der Code braucht 3 bis 40 Zeichen: Buchstaben ohne Umlaute, Ziffern, - und _.",
        "The code takes 3 to 40 characters: letters, digits, - and _.",
    ),
    "discount_value": (
        "Gib entweder percent (bis 100) oder amount an, größer als null.",
        "Give either percent (up to 100) or amount, greater than zero.",
    ),
    "discount_end": ("Der Rabatt braucht ein Enddatum (end).", "The discount needs an end date (end)."),
    "discount_products": ("products ist eine Liste mit höchstens 100 Produkt-ids.", "products is a list of at most 100 product ids."),
    "discount_all": ("auf alle Produkte", "on all products"),
    "discount_minimum": ("ab {amount} Bestellwert", "for orders from {amount}"),
    "discount_uses": ("höchstens {count} Einlösungen", "{count} uses at most"),
    "discount_once": ("einmal je Kunde", "once per customer"),
    "discount_preview": (
        "Rabattcode {code}: {value}, {start} bis {end} ({extra}).",
        "Discount code {code}: {value}, {start} to {end} ({extra}).",
    ),
    "discount_done": (
        "Der Rabattcode {code} ist angelegt: {value}, {start} bis {end} ({extra}).",
        "The discount code {code} is set up: {value}, {start} to {end} ({extra}).",
    ),
    "discount_unknown": ("Einen Rabattcode mit der id {id} finde ich nicht.", "I cannot find a discount code with the id {id}."),
    "discount_over": ("„{name}“ ist schon beendet.", '"{name}" has already ended.'),
    "discount_end_preview": ("Den Rabatt „{name}“ sofort beenden.", 'End the discount "{name}" right away.'),
    "discount_ended": ("Der Rabatt „{name}“ ist beendet.", 'The discount "{name}" has ended.'),
    "campaign_channel": ("channel muss eines davon sein: {channels}.", "channel must be one of: {channels}."),
    "campaign_text": ("Der Entwurf braucht einen Text mit höchstens 20.000 Zeichen.", "The draft needs a text of at most 20,000 characters."),
    "campaign_unknown": ("Den Entwurf {id} gibt es nicht.", "There is no draft {id}."),
    "campaign_saved": (
        "Der Entwurf „{title}“ ist gespeichert. Verschickt wird davon nichts.",
        'The draft "{title}" is saved. Nothing of it is sent.',
    ),
    "campaign_note": ("Entwürfe. Dieses Werkzeug verschickt nichts an Kunden.", "Drafts. This tool sends nothing to customers."),
    # the two fronts
    "writes_off": ("Änderungen sind in diesem Adapter ausgeschaltet.", "Changes are switched off in this adapter."),
    "confirm_needed": (
        "Noch nichts geändert. Zum Ausführen dieselben Angaben mit confirmation={code} schicken (gilt {minutes} Minuten).",
        "Nothing changed yet. To carry it out, send the same values with confirmation={code} (valid for {minutes} minutes).",
    ),
    "confirm_wrong": (
        "Der Bestätigungscode passt nicht zu diesen Angaben oder ist abgelaufen. Es wurde nichts geändert.",
        "The confirmation code does not match these values or has expired. Nothing was changed.",
    ),
    "approval_needed": ("Das geht nur nach der Freigabe des Inhabers.", "This only works after the owner's approval."),
    "event_low_title": ("Bestand knapp: {count} Artikel", "Low stock: {count} articles"),
    "event_low_text": ("Neu bei {limit} oder weniger verfügbar:\n{lines}", "Newly at {limit} or fewer available:\n{lines}"),
    "event_overdue_title": ("{count} Bestellungen warten auf den Versand", "{count} orders are waiting to be shipped"),
    "event_overdue_text": (
        "Länger als {days} Tage bezahlt und nicht versendet: {orders}.",
        "Paid and not shipped for more than {days} days: {orders}.",
    ),
    "card_text": ("Bestellungen zu packen", "orders to pack"),
    "card_later": ("Shopify antwortet gerade nicht", "Shopify is not answering right now"),
    "card_open": ("Noch nicht verbunden", "Not connected yet"),
    "page_title": ("Packliste", "Picking list"),
    "page_print": ("Drucken", "Print"),
}  # fmt: skip


class Texts:
    def __init__(self, lang: str) -> None:
        self.lang = "en" if lang == "en" else "de"

    def __call__(self, key: str, **values: Any) -> str:
        return SENTENCES[key][self.lang == "en"].format(**values)

    def number(self, value: Any) -> str:
        """Up to three decimals, without trailing zeros, in the language's own notation."""
        text = f"{Decimal(str(value)):,.3f}".rstrip("0").rstrip(".")
        return text if self.lang == "en" else text.translate(str.maketrans(",.", ".,"))

    def amount(self, value: Any, unit: str, name: str) -> str:
        return f"{self.number(value)} {unit} {name}" if unit else f"{self.number(value)} × {name}"

    def money(self, value: Any, currency: str) -> str:
        text = f"{Decimal(str(value)):,.2f}"
        text = text if self.lang == "en" else text.translate(str.maketrans(",.", ".,"))
        return f"{text} {'€' if currency == 'EUR' else currency}"

    def date(self, value: date) -> str:
        return f"{value:%Y-%m-%d}" if self.lang == "en" else f"{value:%d.%m.%Y}"
