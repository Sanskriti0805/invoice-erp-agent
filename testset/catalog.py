"""Made-up master data: one buyer, six suppliers, their products.

Every company, address, VAT number and IBAN here is invented for this test set.
Any resemblance to a real business is accidental.
"""
from decimal import Decimal as D

CURRENCY = "CHF"
TAX_RATE = D("8.1")  # Swiss standard VAT rate, in percent

BUYER = {
    "name": "Hirschmatt Apparatebau AG",
    "street": "Werkstrasse 14",
    "city": "8400 Winterthur",
    "country": "Switzerland",
    "customer_no": "K-20417",
}

# layout  -> which drawing function in layouts.py
# lang    -> label language on the invoice
# money   -> "en" 1,234.50 | "ch" 1'234.50 | "plain" 1234.50
# date    -> "iso" 2026-12-03 | "dots" 03.12.2026 | "slash" 03/12/2026 |
#            "d_mon_y" 3 Dec 2026 | "d_month_y" 3 December 2026
# weight  -> share of invoices this supplier sends
SUPPLIERS = [
    {
        "key": "brunnhalde",
        "name": "Brunnhalde Verpackung AG",
        "street": "Industrieweg 7", "city": "3018 Bern", "country": "Schweiz",
        "vat": "CHE-481.220.915 MWST", "iban": "CH56 0483 5012 3456 7800 9",
        "layout": "rechnung", "lang": "de", "money": "ch", "date": "dots", "font": "Helvetica",
        "inv_fmt": "RE-26-{n:05d}", "inv_start": 10344, "weight": 8,
        "products": [
            ("BV-1001", "Faltkarton 400x300x200 mm, braun", "1.85"),
            ("BV-1014", "Faltkarton 600x400x400 mm, doppelwellig", "3.40"),
            ("BV-2030", "Stretchfolie 500 mm x 300 m, transparent", "9.90"),
            ("BV-2077", "Packband PP 48 mm x 66 m, braun", "1.25"),
            ("BV-3102", "Luftpolsterfolie 1 m x 50 m", "32.50"),
            ("BV-3155", "Kantenschutzwinkel 35x35x1000 mm", "0.78"),
            ("BV-4009", "Europalette EPAL 1200x800 mm", "18.60"),
        ],
    },
    {
        "key": "tannwald",
        "name": "Tannwald Elektrotechnik GmbH",
        "street": "Rosenbergstrasse 52", "city": "9000 St. Gallen", "country": "Schweiz",
        "vat": "CHE-207.664.038 MWST", "iban": "CH93 0076 2011 6238 5295 7",
        "layout": "metabox", "lang": "de", "money": "ch", "date": "dots", "font": "Times-Roman",
        "inv_fmt": "{n}", "inv_start": 2026110871, "weight": 5,
        "products": [
            ("TE-5510", "Leitungsschutzschalter B16 1-polig", "6.45"),
            ("TE-5525", "Fehlerstromschutzschalter 40 A 30 mA", "38.90"),
            ("TE-6200", "Installationskabel NYM-J 3x1.5 mm2, 100 m", "84.00"),
            ("TE-6218", "Installationskabel NYM-J 5x2.5 mm2, 50 m", "112.50"),
            ("TE-7003", "Schütz 3-polig 24 V AC, 9 A", "21.30"),
            ("TE-7040", "Not-Aus-Taster mit Gehäuse", "27.80"),
        ],
    },
    {
        "key": "lumeo",
        "name": "Lumeo Office Supplies Ltd",
        "street": "Hardturmstrasse 120", "city": "8005 Zürich", "country": "Switzerland",
        "vat": "CHE-355.901.442 VAT", "iban": "CH21 0900 0000 8765 4321 0",
        "layout": "classic", "lang": "en", "money": "en", "date": "slash", "font": "Helvetica",
        "inv_fmt": "INV-2026-{n:04d}", "inv_start": 412, "weight": 9,
        "products": [
            ("LO-A4-80", "Copy paper A4 80 g, box of 5 reams", "24.90"),
            ("LO-TN-22", "Toner cartridge black, 6000 pages", "89.00"),
            ("LO-FD-10", "Lever arch file 7 cm, blue", "3.20"),
            ("LO-PN-50", "Ballpoint pen blue, pack of 50", "14.50"),
            ("LO-WB-12", "Whiteboard 120x90 cm, magnetic", "118.00"),
            ("LO-CH-01", "Office chair, mesh back, adjustable", "249.00"),
            ("LO-LB-30", "Address labels 70x37 mm, 100 sheets", "19.80"),
        ],
    },
    {
        "key": "kestrel",
        "name": "Kestrel Industrial Components Ltd",
        "street": "Route de Chancy 88", "city": "1213 Petit-Lancy", "country": "Switzerland",
        "vat": "CHE-118.730.256 VAT", "iban": "CH44 0024 0240 5551 2340 Q",
        "layout": "metabox", "lang": "en", "money": "en", "date": "d_mon_y", "font": "Helvetica",
        "inv_fmt": "KIC/{n}", "inv_start": 88213, "weight": 9,
        "products": [
            ("K-BR-6204", "Deep groove ball bearing 6204-2RS", "4.35"),
            ("K-BR-6308", "Deep groove ball bearing 6308-ZZ", "12.80"),
            ("K-VB-A42", "V-belt A42, 13x1067 mm", "7.60"),
            ("K-HX-M10", "Hex bolt M10x40, zinc plated, box of 100", "16.90"),
            ("K-SL-25", "Shaft seal 25x40x7 NBR", "2.15"),
            ("K-CP-19", "Jaw coupling 19 mm bore, with spider", "34.50"),
            ("K-LB-400", "Lithium grease cartridge 400 g", "5.90"),
            ("K-GR-M12", "Gas spring 250 N, M8 ends", "28.40"),
        ],
    },
    {
        "key": "marlowe",
        "name": "Marlowe Lab Supplies Ltd",
        "street": "Gewerbepark 3", "city": "4142 Münchenstein", "country": "Switzerland",
        "vat": "CHE-290.417.683 VAT", "iban": "CH10 0023 0230 9988 7766 5",
        "layout": "minimal", "lang": "en", "money": "plain", "date": "d_month_y", "font": "Courier",
        "inv_fmt": "F-{n:05d}", "inv_start": 871, "weight": 9,
        "products": [
            ("ML-GL-250", "Glass beaker 250 ml, borosilicate", "4.70"),
            ("ML-PT-100", "Pipette tips 100-1000 ul, rack of 96", "8.90"),
            ("ML-NG-M", "Nitrile gloves size M, box of 200", "13.40"),
            ("ML-ET-25", "Ethanol 96%, 2.5 l", "22.00"),
            ("ML-FP-110", "Filter paper 110 mm, pack of 100", "11.60"),
            ("ML-TH-01", "Digital thermometer -50 to 300 C", "39.50"),
            ("ML-SC-50", "Sample containers 50 ml, pack of 500", "64.00"),
        ],
    },
    {
        "key": "quillon",
        "name": "Quillon Tooling Ltd",
        "street": "Via Cantonale 21", "city": "6928 Manno", "country": "Switzerland",
        "vat": "CHE-402.158.779 VAT", "iban": "CH78 0070 0110 0034 5678 9",
        "layout": "qtyfirst", "lang": "en", "money": "en", "date": "iso", "font": "Helvetica",
        "inv_fmt": "QT26-{n}", "inv_start": 1187, "weight": 10,
        "products": [
            ("QT-EM-08", "Solid carbide end mill 8 mm, 4 flute, TiAlN coated, 63 mm overall length", "31.20"),
            ("QT-DR-65", "HSS-Co twist drill 6.5 mm, DIN 338, split point, pack of 10", "18.40"),
            ("QT-IN-CN", "Carbide turning insert CNMG 120408, steel grade, box of 10", "72.00"),
            ("QT-TP-M6", "Machine tap M6x1.0, spiral flute, HSS-E, for blind holes", "9.85"),
            ("QT-CL-01", "Cutting fluid concentrate, water miscible, 20 l canister", "96.00"),
            ("QT-VS-125", "Precision machine vice 125 mm jaw width, hardened and ground", "289.00"),
            ("QT-DG-150", "Digital caliper 150 mm, IP54, with data output", "58.50"),
        ],
    },
]

# A supplier that is NOT in the ERP. Used for the "unknown supplier" case.
UNKNOWN_SUPPLIER = {
    "key": "ostwind",
    "name": "Ostwind Handels GmbH",
    "street": "Seestrasse 301", "city": "8280 Kreuzlingen", "country": "Switzerland",
    "vat": "CHE-733.045.126 VAT", "iban": "CH31 0839 0034 1298 1000 2",
    "layout": "classic", "lang": "en", "money": "en", "date": "iso", "font": "Helvetica",
    "inv_fmt": "OW-{n:04d}", "inv_start": 2291, "weight": 0,
    "products": [],
}


def supplier_by_key(key: str) -> dict:
    for s in SUPPLIERS + [UNKNOWN_SUPPLIER]:
        if s["key"] == key:
            return s
    raise KeyError(key)
