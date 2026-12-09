# SPDX-License-Identifier: AGPL-3.0-or-later
from sellspecht.enrich.impressum import parse_impressum

GMBH = """Impressum
Beispiel Maschinenbau GmbH
Industriestraße 12
70173 Stuttgart
Telefon: +49 711 123456
Geschäftsführer: Dr. Anna Beispiel und Max Muster
Registergericht: Amtsgericht Stuttgart
Registernummer: HRB 123456
USt-IdNr.: DE123456789
"""

KG = """Angaben gemäß § 5 TMG
Muster Anlagenbau GmbH & Co. KG
Am Werk 3, 78048 Villingen-Schwenningen
Sitz der Gesellschaft: Villingen-Schwenningen, Amtsgericht Freiburg HRA 701234
Persönlich haftende Gesellschafterin: Muster Verwaltungs GmbH, Amtsgericht Freiburg HRB 709999,
diese vertreten durch den Geschäftsführer Peter Probe
"""

CH = """Impressum
Probe Technik AG
Bahnhofstrasse 1
CH-8001 Zürich
Vertretungsberechtigte Personen: Laura Test (CEO)
Handelsregister: CHE-123.456.789
"""

EK = """Impressum
Schlosserei Klein e.K.
Hauptstr. 5
88212 Ravensburg
Inhaber: Karl Klein
Amtsgericht Ulm HRA 12345
"""

UG = """Impressum
Startklar UG (haftungsbeschränkt)
vertreten durch die Geschäftsführerin Sabine Neu
Musterweg 2, 80331 München
Eintragung im Handelsregister. Registergericht: München Registernummer: HRB 250000
"""

OBEN = """Impressum
Firma Oben GmbH
Geschäftsführer: siehe oben
10115 Berlin
"""


def test_gmbh_two_directors():
    d = parse_impressum(GMBH)
    assert d.managing_directors == ["Dr. Anna Beispiel", "Max Muster"]
    assert d.register_number == "HRB 123456" and d.register_court == "Stuttgart"
    assert d.postal_code == "70173" and d.city == "Stuttgart" and d.country == "DE"
    assert d.legal_form == "GmbH"


def test_kg_represented_by_gf():
    d = parse_impressum(KG)
    assert d.managing_directors == ["Peter Probe"]
    assert d.legal_form == "GmbH & Co. KG"
    assert d.register_number == "HRA 701234" and d.register_court == "Freiburg"
    assert d.postal_code == "78048"


def test_swiss_ag():
    d = parse_impressum(CH)
    assert d.country == "CH" and d.postal_code == "8001" and d.city == "Zürich"
    assert d.legal_form == "AG"


def test_einzelkaufmann_inhaber():
    d = parse_impressum(EK)
    assert d.managing_directors == ["Karl Klein"] and d.legal_form == "e.K."


def test_ug_geschaeftsfuehrerin():
    d = parse_impressum(UG)
    assert d.managing_directors == ["Sabine Neu"]
    assert d.legal_form == "UG (haftungsbeschränkt)"
    assert d.register_number == "HRB 250000"


def test_no_impressum():
    d = parse_impressum("Willkommen auf unserer Website. Wir bauen Maschinen.")
    assert d.managing_directors == [] and d.postal_code is None and d.register_number is None


def test_siehe_oben_no_name():
    assert parse_impressum(OBEN).managing_directors == []


def test_salutation_stripped():
    d = parse_impressum("Impressum\nBeispielwerk GmbH\nGeschäftsführer: Herr Anton Beispielmann, Frau Maria Test\n86438 Kissing")
    assert d.managing_directors == ["Anton Beispielmann", "Maria Test"]
    assert d.salutations == {"Anton Beispielmann": "Herr", "Maria Test": "Frau"}


def test_register_number_not_postal_code():
    text = ("Musterbau Sondermaschinen GmbH & Co. KG\nAmtsgericht Hannover HRA 12345 Komplementärin: Musterbau "
            "Verwaltungs GmbH\nIndustriestr. 7\n31275 Lehrte")
    d = parse_impressum(text)
    assert d.postal_code == "31275" and d.city == "Lehrte"


def test_company_name_from_legal_form_line():
    d = parse_impressum("Impressum\nAngaben gemäß § 5 TMG\nPPS Musterfeld GmbH\nAm Bach 3\n72221 Haiterbach")
    assert d.company_name == "PPS Musterfeld GmbH"
