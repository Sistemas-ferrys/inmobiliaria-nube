import argparse
import csv
import hashlib
import html
import json
import math
import os
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qsl, parse_qs, urlencode, urlunparse

import httpx
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

AIRTABLE_TOKEN = os.getenv("AIRTABLE_TOKEN")
BASE_ID = os.getenv("AIRTABLE_BASE_ID", "app0rjnoV1oUOi5d8").strip()
BUSQUEDAS_TABLE_ID = os.getenv("AIRTABLE_BUSQUEDAS_TABLE_ID", "tblMfYUAljzFg2B2c").strip()
INMUEBLES_TABLE_ID = os.getenv("AIRTABLE_INMUEBLES_TABLE_ID", "tblNJlxmX9rNwUTS1").strip()
DESTACADOS_TABLE_ID = os.getenv("DESTACADOS_TABLE_ID", "").strip()
CAMPO_VISTO = os.getenv("CAMPO_VISTO", "Visto").strip() or "Visto"
LIMITE_LOCAL_EUR_M2 = float(os.getenv("LIMITE_LOCAL_EUR_M2", "600"))
DESCUENTO_VIVIENDA_PCT = float(os.getenv("DESCUENTO_VIVIENDA_PCT", "20"))
PRECIO_OPORTUNIDAD = float(os.getenv("PRECIO_OPORTUNIDAD", "75000"))
PRECIO_M2_OPORTUNIDAD = float(os.getenv("PRECIO_M2_OPORTUNIDAD", "900"))
ASANA_TASK_GID = os.getenv("ASANA_TASK_GID", "1217677483800374").strip()
ASANA_MENTION_USER_GID = os.getenv("ASANA_MENTION_USER_GID", "634178661575029").strip()
ASANA_MENTION_USER_NAME = os.getenv("ASANA_MENTION_USER_NAME", "Armando").strip() or "Armando"
ASANA_AUTO_COMMENT_MARKER = os.getenv(
    "ASANA_AUTO_COMMENT_MARKER", "Informe automático de captación"
).strip() or "Informe automático de captación"

PORTALES_FASE1 = {"Solvia", "Servihabitat", "Altamira", "Aliseda", "Fotocasa"}
OUT = BASE_DIR / "logs_fase1"


MUNICIPIOS_CADIZ = {
    "alcala de los gazules", "alcala del valle", "algar", "algeciras", "algodonales",
    "arcos de la frontera", "barbate", "los barrios", "benalup casas viejas", "benaocaz",
    "bornos", "el bosque", "cadiz", "castellar de la frontera", "chiclana de la frontera",
    "chipiona", "conil de la frontera", "espera", "el gastor", "grazalema",
    "jerez de la frontera", "jimena de la frontera", "la linea de la concepcion",
    "medina sidonia", "olvera", "paterna de rivera", "prado del rey",
    "el puerto de santa maria", "puerto real", "puerto serrano", "rota", "san fernando",
    "san jose del valle", "san roque", "sanlucar de barrameda", "setenil de las bodegas",
    "tarifa", "torre alhaquime", "trebujena", "ubrique", "vejer de la frontera",
    "villaluenga del rosario", "villamartin", "zahara de la sierra", "san martin del tesorillo",
}

POBLACIONES_FILE = BASE_DIR / "POBLACIONES.txt"

# Se admiten variantes habituales al leer anuncios o configuraciones antiguas,
# pero internamente siempre se trabaja con el nombre oficial completo.
ALIAS_MUNICIPIOS = {
    "chiclana": "chiclana de la frontera",
    "conil": "conil de la frontera",
    "jerez": "jerez de la frontera",
    "la linea": "la linea de la concepcion",
    "el puerto": "el puerto de santa maria",
    "puerto de santa maria": "el puerto de santa maria",
    "puerto de santa maria el": "el puerto de santa maria",
    "sanlucar": "sanlucar de barrameda",
    "vejer": "vejer de la frontera",
    "villamartin de cadiz": "villamartin",
    "zahara": "zahara de la sierra",
}


def load_poblaciones(path=POBLACIONES_FILE):
    """Lee una población por línea. Las líneas vacías y las que empiezan por # se ignoran."""
    if not path.exists():
        raise RuntimeError(
            f"Falta {path}. Crea el archivo con una población por línea; "
            "el sistema no captará inmuebles sin una lista explícita."
        )
    raw_values = {
        norm(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    if not raw_values:
        raise RuntimeError(f"{path} no contiene ninguna población activa")
    unknown = sorted(raw_values - set(DISPLAY_MUNICIPIOS) - set(ALIAS_MUNICIPIOS))
    if unknown:
        raise RuntimeError(
            "Poblaciones no reconocidas en POBLACIONES.txt: " + ", ".join(unknown)
        )
    return {ALIAS_MUNICIPIOS.get(value, value) for value in raw_values}


def norm(s):
    s = str(s or "").lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _municipio_pattern(name, *, alias=False):
    """Patrón de municipio evitando que un nombre corto sea el prefijo de otra localidad."""
    escaped = re.escape(name)
    # Casos problemáticos reales: "Jerez de los Caballeros" y
    # "San Fernando de Henares" no deben convertirse en municipios de Cádiz.
    # Para alias cortos y municipios que pueden actuar como prefijo, rechazamos
    # una continuación inmediata "de ...". Los nombres oficiales largos siguen
    # coincidiendo antes sin perder anuncios como "Jerez de la Frontera".
    needs_no_de_suffix = alias or name in {"san fernando"}
    suffix = r"(?! de(?: |$))" if needs_no_de_suffix else ""
    return rf"(?:^| ){escaped}{suffix}(?: |$)"


def cadiz_ok(text, listing_url):
    # IMPORTANTE: nunca validamos Cádiz por la URL de la búsqueda, porque una web
    # puede mezclar resultados de otras provincias. Solo usamos los datos del
    # propio anuncio y su URL individual.
    blob = norm(f"{text} {listing_url}")
    if re.search(r"(?:^| )cadiz(?: |$)", blob):
        return True
    for name in sorted(MUNICIPIOS_CADIZ, key=len, reverse=True):
        if re.search(_municipio_pattern(name), blob):
            return True
    for alias in sorted(ALIAS_MUNICIPIOS, key=len, reverse=True):
        if re.search(_municipio_pattern(alias, alias=True), blob):
            return True
    return False


def parse_number_es(raw):
    if not raw:
        return None
    x = raw.strip().replace(" ", "")
    if "." in x and "," in x:
        x = x.replace(".", "").replace(",", ".")
    elif "," in x:
        x = x.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", x):
        x = x.replace(".", "")
    try:
        return float(x)
    except ValueError:
        return None


def price_from(text):
    # Evita confundir "Precio/m² 1.000 €" con el precio total del inmueble.
    cleaned = re.sub(
        r"Precio\s*/?\s*m(?:²|2)\s*[:=-]?\s*\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?\s*€",
        " ", text, flags=re.I
    )
    vals = re.findall(r"(?<!\d)(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d{4,9}(?:,\d{1,2})?)\s*€", cleaned)
    for v in vals:
        n = parse_number_es(v)
        if n and n >= 1000:
            return n
    return None


def surface_from(text):
    # Admite superficies como 81,62 m² y 1.133 m².
    m = re.search(
        r"(?<!\d)(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d{1,4}(?:[,.]\d{1,2})?)\s*m\s*(?:²|2)\b",
        text, re.I
    )
    return parse_number_es(m.group(1)) if m else None


def canonical_url(href, base):
    u = urljoin(base, href)
    p = urlparse(u)
    # En los anuncios, los parámetros de galería/medición no forman parte de la identidad.
    keep = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
            if k.lower() not in {"from", "multimedia", "isgalleryopen", "iszoomgalleryopen", "utm_source", "utm_medium", "utm_campaign"}]
    return urlunparse((p.scheme, p.netloc, p.path.rstrip("/"), "", urlencode(keep), ""))


def get_records_airtable():
    if not AIRTABLE_TOKEN:
        raise RuntimeError("No encuentro AIRTABLE_TOKEN en .env")
    url = f"https://api.airtable.com/v0/{BASE_ID}/{BUSQUEDAS_TABLE_ID}"
    headers = {"Authorization": f"Bearer {AIRTABLE_TOKEN}"}
    params = {"pageSize": 100}
    out = []
    offset = None
    while True:
        if offset:
            params["offset"] = offset
        r = httpx.get(url, headers=headers, params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
        out.extend(data.get("records", []))
        offset = data.get("offset")
        if not offset:
            return out


def active_phase1_searches(records):
    rows = []
    for r in records:
        f = r.get("fields", {})
        if not f.get("Activa"):
            continue
        portal = f.get("Portal")
        url = f.get("Búsqueda exacta")
        if portal not in PORTALES_FASE1 or not url or not str(url).startswith(("http://", "https://")):
            continue
        rows.append({
            "record_id": r.get("id"),
            "clave": f.get("Clave búsqueda", ""),
            "portal": portal,
            "url": url,
            "tipo_busqueda": f.get("Tipo", ""),
        })
    rows.sort(key=lambda x: (x["portal"], x["clave"]))
    return rows


def nearest_text(locator, css):
    try:
        parent = locator.locator(css)
        if parent.count():
            return " ".join(parent.first.inner_text(timeout=2000).split())
    except Exception:
        pass
    return ""


def extract_solvia(page, search):
    out = []
    # Solo enlaces reales de ficha Solvia. Los botones de compartir (WhatsApp/Telegram)
    # contienen la URL del inmueble dentro de sus parámetros y antes se colaban aquí.
    links = page.locator('a[href]')
    seen = set()
    for i in range(links.count()):
        a = links.nth(i)
        href = a.get_attribute("href") or ""
        url = canonical_url(href, page.url)
        p = urlparse(url)
        if p.netloc not in {"www.solvia.es", "solvia.es"}:
            continue
        if not p.path.startswith("/es/propiedades/comprar/"):
            continue
        if url in seen:
            continue
        seen.add(url)
        text = nearest_text(a, "xpath=ancestor::div[contains(concat(' ', normalize-space(@class), ' '), ' house ')][1]")
        if not text:
            continue
        title = " ".join(a.inner_text().split())
        if re.fullmatch(r"\d+\s*/\s*\d+", title or ""):
            title = ""
        last = p.path.rstrip("/").split("/")[-1]
        m = re.search(r"-(\d+)$", last)
        ref = m.group(1) if m else ""
        if not ref:
            continue
        out.append(make_item(search, url, ref, title, text))
    return out


def extract_servihabitat(page, search):
    out = []
    links = page.locator('a.features.vivienda[href*="/es/venta/vivienda-"]')
    seen = set()
    for i in range(links.count()):
        a = links.nth(i)
        url = canonical_url(a.get_attribute("href") or "", page.url)
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        text = " ".join(a.inner_text().split())
        ref = urlparse(url).path.rstrip("/").split("/")[-1]
        title = text
        out.append(make_item(search, url, ref, title, text))
    return out


def extract_altamira(page, search):
    out = []
    links = page.locator('a.minifichaLink[href*="/venta-de-"]')
    seen = set()
    for i in range(links.count()):
        a = links.nth(i)
        url = canonical_url(a.get_attribute("href") or "", page.url)
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        text = " ".join(a.inner_text().split())
        m = re.search(r"REF:\s*([A-Z0-9_\-]+)", text, re.I)
        ref = m.group(1) if m else urlparse(url).path.rstrip("/").split("/")[-3]
        out.append(make_item(search, url, ref, "", text))
    return out


def extract_aliseda(page, search):
    out = []
    links = page.locator('a.card[href^="/inmueble/"]')
    seen = set()
    for i in range(links.count()):
        a = links.nth(i)
        url = canonical_url(a.get_attribute("href") or "", page.url)
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        text = " ".join(a.inner_text().split())
        ref = urlparse(url).path.rstrip("/").split("/")[-1]
        out.append(make_item(search, url, ref, "", text))
    return out


def extract_fotocasa(page, search):
    out = []
    links = page.locator('article a[href*="/es/comprar/vivienda/"]')
    seen = set()
    for i in range(links.count()):
        a = links.nth(i)
        href = a.get_attribute("href") or ""
        if not re.search(r"/\d+/d(?:[?#]|$)", href):
            continue
        url = canonical_url(href, page.url)
        if url in seen:
            continue
        seen.add(url)
        text = nearest_text(a, "xpath=ancestor::article[1]")
        if not text:
            continue
        title = " ".join(a.inner_text().split())
        m = re.search(r"/(\d+)/d$", urlparse(url).path)
        ref = m.group(1) if m else ""
        out.append(make_item(search, url, ref, title, text))
    return out


EXTRACTORS = {
    "Solvia": extract_solvia,
    "Servihabitat": extract_servihabitat,
    "Altamira": extract_altamira,
    "Aliseda": extract_aliseda,
    "Fotocasa": extract_fotocasa,
}



DISPLAY_MUNICIPIOS = {
    "alcala de los gazules": "Alcalá de los Gazules",
    "alcala del valle": "Alcalá del Valle",
    "algar": "Algar", "algeciras": "Algeciras", "algodonales": "Algodonales",
    "arcos de la frontera": "Arcos de la Frontera", "barbate": "Barbate",
    "los barrios": "Los Barrios", "benalup casas viejas": "Benalup-Casas Viejas",
    "benaocaz": "Benaocaz", "bornos": "Bornos", "el bosque": "El Bosque",
    "cadiz": "Cádiz", "castellar de la frontera": "Castellar de la Frontera",
    "chiclana de la frontera": "Chiclana de la Frontera", "chipiona": "Chipiona",
    "conil de la frontera": "Conil de la Frontera", "espera": "Espera",
    "el gastor": "El Gastor", "grazalema": "Grazalema",
    "jerez de la frontera": "Jerez de la Frontera",
    "jimena de la frontera": "Jimena de la Frontera",
    "la linea de la concepcion": "La Línea de la Concepción",
    "medina sidonia": "Medina Sidonia", "olvera": "Olvera",
    "paterna de rivera": "Paterna de Rivera", "prado del rey": "Prado del Rey",
    "el puerto de santa maria": "El Puerto de Santa María",
    "puerto real": "Puerto Real", "puerto serrano": "Puerto Serrano",
    "rota": "Rota", "san fernando": "San Fernando",
    "san jose del valle": "San José del Valle", "san roque": "San Roque",
    "sanlucar de barrameda": "Sanlúcar de Barrameda",
    "setenil de las bodegas": "Setenil de las Bodegas", "tarifa": "Tarifa",
    "torre alhaquime": "Torre Alháquime", "trebujena": "Trebujena",
    "ubrique": "Ubrique", "vejer de la frontera": "Vejer de la Frontera",
    "villaluenga del rosario": "Villaluenga del Rosario",
    "villamartin": "Villamartín", "zahara de la sierra": "Zahara de la Sierra",
    "san martin del tesorillo": "San Martín del Tesorillo",
}

def infer_location(text, url):
    blob = norm(f"{text} {url}")
    # Recogemos todos los municipios posibles y elegimos el que aparece antes
    # en el anuncio. Así, en "Jerez, Cádiz" se toma Jerez como municipio y Cádiz
    # como provincia, en vez de quedarse con la palabra Cádiz.
    matches = []
    for key in DISPLAY_MUNICIPIOS:
        m = re.search(_municipio_pattern(key), blob)
        if m:
            matches.append((m.start(), -len(key), key))
    for key, canonical in ALIAS_MUNICIPIOS.items():
        m = re.search(_municipio_pattern(key, alias=True), blob)
        if m:
            matches.append((m.start(), -len(key), canonical))
    if not matches:
        return ""
    _, _, canonical = min(matches)
    return DISPLAY_MUNICIPIOS[canonical]

def infer_type(text, url):
    blob = norm(f"{text} {url}")
    choices = [
        ("chalet independiente", "Chalet independiente"),
        ("chalet adosado", "Chalet adosado"),
        ("duplex", "Dúplex"),
        ("atico", "Ático"),
        ("apartamento", "Apartamento"),
        ("piso", "Piso"),
        ("casa", "Casa"),
        ("trastero", "Trastero"),
        ("garaje", "Garaje"),
        ("local", "Local"),
        ("terreno", "Terreno"),
        ("nave", "Nave"),
    ]
    for needle, label in choices:
        if needle in blob:
            return label
    return ""

def infer_address(portal, text, location):
    # Solo guardamos dirección cuando el patrón es suficientemente claro.
    if not text or not location:
        return ""
    if portal == "Aliseda":
        m = re.search(
            r"(?:Piso|Casa|Chalet(?: adosado| independiente)?|Apartamento|Ático|Atico|Dúplex|Duplex|Trastero|Garaje|Local|Terreno)\s+en\s+(.+?),\s+[^,]+,\s*C[aá]diz\b",
            text, re.I
        )
        if m:
            return " ".join(m.group(1).split())[:250]
    if portal == "Solvia":
        m = re.search(r"\s-\s([^|]+?)\s+\d+(?:[.,]\d+)?\s*m\s*(?:²|2)\b", text, re.I)
        if m:
            value = " ".join(m.group(1).split())
            if len(value) <= 250:
                return value
    return ""

def status_notes(text):
    blob = norm(text)
    tags = []
    checks = [
        ("sin posesion", "Sin posesión"),
        ("ocupado", "Ocupado"),
        ("copropiedad", "Copropiedad"),
        ("alquilado", "Alquilado"),
        ("situacion especial", "En situación especial"),
        ("obra nueva", "Obra nueva"),
    ]
    for needle, label in checks:
        if needle in blob and label not in tags:
            tags.append(label)
    return " · ".join(tags)


# ===== CLASIFICACIÓN COMERCIAL =====
AUCTION_PORTALS = {
    "BOE Subastas",
    "ViaSubasta",
    "Subastic",
    "eActivos",
    "IAG Auction",
}

def _contains_phrase(blob, phrases):
    return any(re.search(rf"(?:^|\s){re.escape(p)}(?:\s|$)", blob) for p in phrases)

def infer_classification(search, text, url):
    portal = str(search.get("portal") or "")
    source_type_raw = str(search.get("tipo_busqueda") or "")
    source_type = norm(source_type_raw)
    blob = norm(f"{source_type_raw} {text} {url}")

    if _contains_phrase(blob, ("cdr", "cesion de remate", "cesiones de remate", "cesion remate")):
        return "CDR"

    if _contains_phrase(blob, (
        "ocupado", "ocupada", "ocupados", "ocupadas", "occupied",
        "sin posesion", "sin la posesion", "sin entrega de posesion",
        "ocupacion ilegal", "ocupado ilegalmente", "inmueble ocupado",
        "sin acceso al inmueble",
    )):
        return "OKU"

    if _contains_phrase(blob, (
        "alquilado", "alquilada", "alquilados", "alquiladas",
        "arrendado", "arrendada", "arrendados", "arrendadas",
        "con inquilino", "con inquilinos",
        "contrato de alquiler vigente", "contrato de arrendamiento vigente",
        "tenant", "tenanted",
    )):
        return "ALK"

    if (
        portal in AUCTION_PORTALS
        or source_type in {"subastas", "subasta", "concurso", "concursos"}
        or _contains_phrase(blob, (
            "subasta", "subastas", "lote de subasta", "procedimiento de subasta",
            "liquidacion concursal", "concurso de acreedores",
        ))
    ):
        return "SUBASTA"

    if _contains_phrase(blob, (
        "reo", "real estate owned", "bank owned",
        "activo adjudicado", "activo bancario adjudicado",
        "inmueble adjudicado", "propiedad adjudicada",
        "procedente de entidad financiera", "propiedad bancaria",
    )):
        return "REO"

    if source_type == "reestructuracion bancaria":
        return "REO"

    return ""


def stable_id(item):
    portal = re.sub(r"[^A-Z0-9]+", "_", item["portal"].upper()).strip("_")
    if item.get("referencia"):
        return f"{portal}|{item['referencia']}"
    if item.get("url"):
        return f"{portal}|URL|{item['url']}"
    raw = "|".join([
        norm(item.get("ubicacion")),
        str(item.get("superficie_m2") or ""),
        norm(item.get("tipo_activo")),
    ])
    return f"{portal}|FP|{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:18]}"


def normalize_refcat(value):
    """Normaliza y valida una referencia catastral española de 20 caracteres."""
    value = re.sub(r"[^0-9A-Z]", "", str(value or "").upper())
    if re.fullmatch(r"[0-9A-Z]{18}[A-Z]{2}", value):
        return value
    return ""


def extract_refcat(text):
    """Extrae una referencia catastral sin confundirla con la referencia comercial."""
    source = str(text or "").upper()
    labelled = re.compile(
        r"(?:REFERENCIA\s+CATASTRAL|REF\.?\s*CATASTRAL|REFCAT)\s*[:#\-]?\s*"
        r"([0-9A-Z](?:[0-9A-Z\s\-]{17,28})[A-Z])",
        re.I,
    )
    for match in labelled.finditer(source):
        compact = re.sub(r"[^0-9A-Z]", "", match.group(1).upper())
        for length in (20,):
            refcat = normalize_refcat(compact[:length])
            if refcat:
                return refcat
    # Muchos portales muestran la referencia sin etiqueta, pero siempre son 20
    # caracteres y terminan en dos letras de control.
    for match in re.finditer(r"(?<![0-9A-Z])([0-9A-Z]{18}[A-Z]{2})(?![0-9A-Z])", source):
        refcat = normalize_refcat(match.group(1))
        if refcat:
            return refcat
    return ""


def maps_url_for_address(address, location):
    parts = [str(address or "").strip(), str(location or "").strip(), "Cádiz, España"]
    query = ", ".join(dict.fromkeys(x for x in parts if x))
    if not address or not query:
        return ""
    return "https://www.google.com/maps/search/?" + urlencode({"api": "1", "query": query})


def catastro_coordinates(refcat):
    """Consulta el servicio público de Catastro y devuelve latitud/longitud WGS84."""
    parcel_ref = normalize_refcat(refcat)[:14]
    if len(parcel_ref) != 14:
        return None
    endpoints = [
        "https://www1.sedecatastro.gob.es/CYCBienInmueble/OVCCoordenadas.asmx/Consulta_CPMRC",
        "https://ovc.catastro.meh.es/ovcservweb/OVCSWLocalizacionRC/OVCCoordenadas.asmx/Consulta_CPMRC",
    ]
    params = {"Provincia": "", "Municipio": "", "SRS": "EPSG:4326", "RC": parcel_ref}
    for endpoint in endpoints:
        try:
            response = httpx.get(endpoint, params=params, timeout=25, follow_redirects=True)
            response.raise_for_status()
            mx = re.search(r"<(?:\w+:)?xcen>([^<]+)</(?:\w+:)?xcen>", response.text, re.I)
            my = re.search(r"<(?:\w+:)?ycen>([^<]+)</(?:\w+:)?ycen>", response.text, re.I)
            if not (mx and my):
                continue
            longitude, latitude = float(mx.group(1).replace(",", ".")), float(my.group(1).replace(",", "."))
            if -10 <= longitude <= 5 and 35 <= latitude <= 44:
                return latitude, longitude
        except Exception:
            continue
    return None


def maps_url_for_refcat(refcat):
    coordinates = catastro_coordinates(refcat)
    if not coordinates:
        return ""
    latitude, longitude = coordinates
    return "https://www.google.com/maps/search/?" + urlencode(
        {"api": "1", "query": f"{latitude:.8f},{longitude:.8f}"}
    )


def enrich_location_data(context, items):
    """Busca la RC en cada ficha y calcula Maps; la dirección es el fallback."""
    detail = context.new_page()
    try:
        for index, item in enumerate(items, 1):
            refcat = item.get("ref_catastral") or extract_refcat(item.get("texto_tarjeta"))
            if not refcat and str(item.get("url") or "").startswith(("http://", "https://")):
                try:
                    detail.goto(item["url"], wait_until="domcontentloaded", timeout=35000)
                    detail.wait_for_timeout(500)
                    refcat = extract_refcat(safe_text(detail.locator("body"))[:100000])
                except Exception:
                    pass
            item["ref_catastral"] = refcat or ""
            item["url_maps"] = maps_url_for_refcat(refcat) if refcat else ""
            item["maps_exact"] = bool(item["url_maps"])
            if not item["url_maps"]:
                item["url_maps"] = maps_url_for_address(item.get("direccion"), item.get("ubicacion"))
            if index % 25 == 0:
                print(f"    Ubicaciones revisadas: {index}/{len(items)}")
    finally:
        detail.close()

def make_item(search, url, ref, title, text):
    ok = cadiz_ok(text, url)
    # Título legible si no vino de un enlace concreto.
    if not title:
        # Quita prefijos visuales obvios y deja una muestra compacta.
        title = text[:220]
    ubicacion = infer_location(text, url)
    tipo = infer_type(text, url)
    direccion = infer_address(search["portal"], text, ubicacion)
    clasificacion = infer_classification(search, text, url)
    item = {
        "portal": search["portal"],
        "clave_busqueda": search["clave"],
        "referencia": ref,
        "url": url,
        "titulo": title[:350],
        "precio": price_from(text),
        "superficie_m2": surface_from(text),
        "cadiz_ok": ok,
        "ubicacion": ubicacion,
        "direccion": direccion,
        "ref_catastral": extract_refcat(text),
        "url_maps": "",
        "maps_exact": False,
        "tipo_activo": tipo,
        "clasificacion_activo": clasificacion,
        "observaciones_auto": status_notes(text),
        "texto_tarjeta": text[:1500],
    }
    item["id_unico"] = stable_id(item)
    return item


def scroll_until_stable(page, max_rounds=8):
    last_height = 0
    stable = 0
    for _ in range(max_rounds):
        height = page.evaluate("document.body.scrollHeight")
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(1200)
        new_height = page.evaluate("document.body.scrollHeight")
        if new_height <= last_height or new_height == height:
            stable += 1
        else:
            stable = 0
        last_height = new_height
        if stable >= 2:
            break
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(500)


def listing_signature(page, portal):
    selectors = {
        "Fotocasa": 'article a[href*="/es/comprar/vivienda/"]',
        "Aliseda": 'a.card[href^="/inmueble/"]',
        "Altamira": 'a.minifichaLink[href*="/venta-de-"]',
    }
    css = selectors.get(portal)
    if not css:
        return ()
    try:
        vals = page.locator(css).evaluate_all(
            "els => els.slice(0,5).map(e => e.href || e.getAttribute('href') || '')"
        )
        return tuple(vals)
    except Exception:
        return ()


def next_page(page, portal):
    candidates = []
    if portal == "Fotocasa":
        candidates = [
            'a[aria-label="Ir a la siguiente página"]',
            'button[aria-label="Ir a la siguiente página"]',
        ]
    elif portal == "Aliseda":
        candidates = [
            'button.mat-mdc-paginator-navigation-next',
            'button[aria-label*="siguiente" i]',
        ]
    elif portal == "Altamira":
        candidates = [
            '.property-1default-distribuci1 a:has-text("Siguiente")',
        ]

    before = listing_signature(page, portal)
    for css in candidates:
        loc = page.locator(css)
        if not loc.count() or not loc.first.is_visible():
            continue
        disabled = (
            loc.first.get_attribute("disabled") is not None
            or loc.first.get_attribute("aria-disabled") == "true"
            or "disabled" in (loc.first.get_attribute("class") or "").lower()
        )
        if disabled:
            continue
        try:
            loc.first.click(timeout=5000)
        except Exception:
            continue

        # En React/Angular la URL puede no cambiar. Esperamos a que cambien las fichas.
        for _ in range(20):
            page.wait_for_timeout(500)
            after = listing_signature(page, portal)
            if after and after != before:
                return True
        return False
    return False


def solvia_page_urls(page, base_url):
    try:
        txt = page.locator("pagination-controls").inner_text(timeout=2000)
        m = re.search(r"page\s+\d+\s*/\s*(\d+)", txt, re.I)
        total = int(m.group(1)) if m else 1
    except Exception:
        total = 1
    urls = []
    p = urlparse(base_url)
    q = dict(parse_qsl(p.query, keep_blank_values=True))
    for n in range(1, min(total, 100) + 1):
        q2 = dict(q)
        q2["numeroPagina"] = str(n)
        urls.append(urlunparse((p.scheme, p.netloc, p.path, p.params, urlencode(q2), p.fragment)))
    return urls


def scrape_search(page, search):
    portal = search["portal"]
    extractor = EXTRACTORS[portal]
    all_items = {}

    page.goto(search["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    scroll_until_stable(page)

    if portal == "Solvia":
        urls = solvia_page_urls(page, search["url"])
        for idx, u in enumerate(urls, 1):
            if idx > 1:
                page.goto(u, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2500)
                scroll_until_stable(page)
            for item in extractor(page, search):
                all_items[item["url"]] = item
        return list(all_items.values())

    # Primera página + paginación segura cuando la conocemos.
    for _ in range(30):
        for item in extractor(page, search):
            all_items[item["url"]] = item
        if not next_page(page, portal):
            break
        scroll_until_stable(page)

    return list(all_items.values())


def write_csv(rows):
    fields = ["id_unico", "portal", "clave_busqueda", "referencia", "url", "tipo_activo", "clasificacion_activo", "ubicacion", "direccion", "ref_catastral", "url_maps", "maps_exact", "titulo", "precio", "superficie_m2", "cadiz_ok", "observaciones_auto", "texto_tarjeta"]
    with (OUT / "inmuebles_preview.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)



def airtable_headers():
    if not AIRTABLE_TOKEN:
        raise RuntimeError("No encuentro AIRTABLE_TOKEN en .env")
    return {"Authorization": f"Bearer {AIRTABLE_TOKEN}", "Content-Type": "application/json"}

def get_inmuebles_airtable():
    url = f"https://api.airtable.com/v0/{BASE_ID}/{INMUEBLES_TABLE_ID}"
    params = {"pageSize": 100}
    out = []
    offset = None
    while True:
        if offset:
            params["offset"] = offset
        r = httpx.get(url, headers=airtable_headers(), params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
        out.extend(data.get("records", []))
        offset = data.get("offset")
        if not offset:
            return out

def create_airtable(records):
    if not records:
        return
    url = f"https://api.airtable.com/v0/{BASE_ID}/{INMUEBLES_TABLE_ID}"
    for i in range(0, len(records), 10):
        batch = records[i:i+10]
        r = httpx.post(
            url, headers=airtable_headers(),
            json={"records": [{"fields": x} for x in batch], "typecast": False},
            timeout=30
        )
        r.raise_for_status()
        time.sleep(0.25)

def update_airtable(records):
    if not records:
        return
    url = f"https://api.airtable.com/v0/{BASE_ID}/{INMUEBLES_TABLE_ID}"
    for i in range(0, len(records), 10):
        batch = records[i:i+10]
        payload = {"records": [{"id": x["record_id"], "fields": x["fields"]} for x in batch], "typecast": False}
        r = httpx.patch(url, headers=airtable_headers(), json=payload, timeout=30)
        r.raise_for_status()
        time.sleep(0.25)


def airtable_table_records(table_id):
    url = f"https://api.airtable.com/v0/{BASE_ID}/{table_id}"
    out, offset = [], None
    while True:
        params = {"pageSize": 100}
        if offset:
            params["offset"] = offset
        r = httpx.get(url, headers=airtable_headers(), params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
        out.extend(data.get("records", []))
        offset = data.get("offset")
        if not offset:
            return out


def ensure_destacados_table():
    """Devuelve el ID de Destacados; intenta crearla si no se configuró todavía."""
    if DESTACADOS_TABLE_ID:
        return DESTACADOS_TABLE_ID
    url = f"https://api.airtable.com/v0/meta/bases/{BASE_ID}/tables"
    r = httpx.get(url, headers=airtable_headers(), timeout=30)
    r.raise_for_status()
    for table in r.json().get("tables", []):
        if norm(table.get("name")) == "destacados":
            return table["id"]
    fields = [
        {"name": "ID único", "type": "singleLineText"},
        {"name": "URL anuncio", "type": "url"},
        {"name": "Web de origen", "type": "singleLineText"},
        {"name": "Ubicación", "type": "singleLineText"},
        {"name": "Tipo de activo", "type": "singleLineText"},
        {"name": "Precio", "type": "currency", "options": {"precision": 2, "symbol": "€"}},
        {"name": "Superficie m²", "type": "number", "options": {"precision": 2}},
        {"name": "Precio/m²", "type": "number", "options": {"precision": 2}},
        {"name": "Motivo destacado", "type": "multilineText"},
        {"name": "Fecha detección", "type": "date", "options": {"dateFormat": {"name": "iso"}}},
    ]
    r = httpx.post(
        url, headers=airtable_headers(),
        json={"name": "Destacados", "description": "Oportunidades detectadas automáticamente", "fields": fields},
        timeout=30,
    )
    if r.status_code == 403:
        raise RuntimeError(
            "No se pudo crear la tabla Destacados: el token necesita el permiso schema.bases:write. "
            "Créala una vez o indica DESTACADOS_TABLE_ID en .env."
        )
    r.raise_for_status()
    return r.json()["id"]


def median(values):
    values = sorted(values)
    if not values:
        return None
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def build_destacados(rows, today):
    """Reglas prudentes y explicables; no constituyen una valoración profesional."""
    residential = {"piso", "apartamento", "atico", "duplex", "casa", "chalet", "chalet adosado", "chalet independiente", "vivienda"}
    samples = {}
    for item in rows:
        price, surface = item.get("precio"), item.get("superficie_m2")
        if price and surface and surface > 0 and norm(item.get("tipo_activo")) in residential:
            samples.setdefault(norm(item.get("ubicacion")), []).append(price / surface)

    result = []
    for item in rows:
        price, surface = item.get("precio"), item.get("superficie_m2")
        if not price or not surface or surface <= 0:
            continue
        eur_m2 = price / surface
        reasons = []
        item_type = norm(item.get("tipo_activo"))
        location = norm(item.get("ubicacion"))
        local_sample = samples.get(location, [])
        local_median = median(local_sample) if len(local_sample) >= 3 else None
        if item_type in residential and local_median:
            threshold = local_median * (1 - DESCUENTO_VIVIENDA_PCT / 100)
            if eur_m2 <= threshold:
                reasons.append(
                    f"Vivienda {DESCUENTO_VIVIENDA_PCT:.0f}% o más por debajo de la mediana "
                    f"detectada en {item.get('ubicacion')} ({local_median:,.0f} €/m²)"
                )
        if item_type in {"local", "nave"} and eur_m2 <= LIMITE_LOCAL_EUR_M2:
            reasons.append(f"{item.get('tipo_activo')} por debajo de {LIMITE_LOCAL_EUR_M2:,.0f} €/m²")
        if price <= PRECIO_OPORTUNIDAD and eur_m2 <= PRECIO_M2_OPORTUNIDAD:
            reasons.append(
                f"Precio ≤ {PRECIO_OPORTUNIDAD:,.0f} € y precio/m² ≤ {PRECIO_M2_OPORTUNIDAD:,.0f} €"
            )
        if not reasons:
            continue
        result.append({
            "ID único": item["id_unico"], "URL anuncio": item["url"],
            "Web de origen": item["portal"], "Ubicación": item.get("ubicacion") or "",
            "Tipo de activo": item.get("tipo_activo") or "", "Precio": price,
            "Superficie m²": surface, "Precio/m²": round(eur_m2, 2),
            "Motivo destacado": " · ".join(reasons), "Fecha detección": today,
        })
    return result


def upsert_destacados(table_id, rows):
    existing = airtable_table_records(table_id)
    by_id = {str(r.get("fields", {}).get("ID único", "")).strip(): r for r in existing}
    creates, updates = [], []
    for fields in rows:
        record = by_id.get(fields["ID único"])
        if record:
            updates.append({"record_id": record["id"], "fields": fields})
        else:
            creates.append(fields)
    url = f"https://api.airtable.com/v0/{BASE_ID}/{table_id}"
    for batch_start in range(0, len(creates), 10):
        batch = creates[batch_start:batch_start + 10]
        r = httpx.post(url, headers=airtable_headers(), json={"records": [{"fields": x} for x in batch]}, timeout=30)
        r.raise_for_status()
    for batch_start in range(0, len(updates), 10):
        batch = updates[batch_start:batch_start + 10]
        r = httpx.patch(url, headers=airtable_headers(), json={"records": [{"id": x["record_id"], "fields": x["fields"]} for x in batch]}, timeout=30)
        r.raise_for_status()
    return len(creates), len(updates)

def comparable_number(v):
    if v is None or v == "":
        return None
    try:
        return round(float(v), 2)
    except Exception:
        return v

def build_plan(rows, existing_records, today):
    by_id = {}
    by_url = {}
    for rec in existing_records:
        f = rec.get("fields", {})
        if f.get("ID único"):
            by_id[str(f["ID único"]).strip()] = rec
        if f.get("URL anuncio"):
            by_url[canonical_url(str(f["URL anuncio"]), str(f["URL anuncio"]))] = rec

    creates = []
    updates = []
    existing_count = 0
    unchanged = 0
    per_portal = {}

    for item in rows:
        portal = item["portal"]
        pp = per_portal.setdefault(portal, {"encontrados": 0, "nuevos": 0, "existentes": 0, "actualizados": 0})
        pp["encontrados"] += 1

        rec = by_id.get(item["id_unico"]) or by_url.get(item["url"])
        if rec is None:
            fields = {
                "ID único": item["id_unico"],
                "Web de origen": item["portal"],
                "Referencia": item["referencia"],
                "URL anuncio": item["url"],
                "Primera detección": today,
                "Última revisión": today,
            }
            if item.get("tipo_activo"):
                fields["Tipo de activo"] = item["tipo_activo"]
            if item.get("clasificacion_activo"):
                fields["Clasificación activo"] = item["clasificacion_activo"]
            if item.get("ubicacion"):
                fields["Ubicación"] = item["ubicacion"]
            if item.get("direccion"):
                fields["Dirección"] = item["direccion"]
            if item.get("ref_catastral"):
                fields["Ref. Catastral"] = item["ref_catastral"]
            if item.get("url_maps"):
                fields["URL Maps"] = item["url_maps"]
            if item.get("precio") is not None:
                fields["Precio"] = item["precio"]
            if item.get("superficie_m2") is not None:
                fields["Superficie m²"] = item["superficie_m2"]
            if item.get("observaciones_auto"):
                fields["Observaciones"] = item["observaciones_auto"]
            creates.append(fields)
            pp["nuevos"] += 1
            continue

        existing_count += 1
        pp["existentes"] += 1
        old = rec.get("fields", {})
        changes = {}

        candidates = {
            "Web de origen": item["portal"],
            "Referencia": item["referencia"],
            "URL anuncio": item["url"],
            "Tipo de activo": item.get("tipo_activo"),
            "Clasificación activo": item.get("clasificacion_activo"),
            "Ubicación": item.get("ubicacion"),
            "Dirección": item.get("direccion"),
            "Ref. Catastral": item.get("ref_catastral"),
            "URL Maps": item.get("url_maps"),
            "Precio": item.get("precio"),
            "Superficie m²": item.get("superficie_m2"),
        }

        for key, newval in candidates.items():
            # Nunca borramos un dato existente por una extracción vacía.
            if newval is None or newval == "":
                continue
            oldval = old.get(key)
            # Un enlace aproximado por dirección nunca sustituye a otro enlace
            # ya guardado. Solo una ubicación exacta obtenida de Catastro puede hacerlo.
            if key == "URL Maps" and oldval and not item.get("maps_exact"):
                continue
            if key in {"Precio", "Superficie m²"}:
                if comparable_number(oldval) != comparable_number(newval):
                    changes[key] = newval
            else:
                if str(oldval or "").strip() != str(newval).strip():
                    changes[key] = newval

        # Si el registro se localizó por URL pero no tenía el ID estable correcto, lo completamos.
        if not old.get("ID único"):
            changes["ID único"] = item["id_unico"]

        if changes:
            # Si cambia cualquier dato relevante, vuelve a la cola de revisión humana.
            changes[CAMPO_VISTO] = False
            changes["Última revisión"] = today
            updates.append({"record_id": rec["id"], "fields": changes, "id_unico": item["id_unico"], "portal": portal})
            pp["actualizados"] += 1
        else:
            unchanged += 1

    return {
        "creates": creates,
        "updates": updates,
        "existing_count": existing_count,
        "unchanged": unchanged,
        "per_portal": per_portal,
    }

def _asana_headers():
    token = os.getenv("ASANA_TOKEN", "").strip()
    if not token:
        return None
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def asana_update_description(text):
    headers = _asana_headers()
    if not headers:
        print("AVISO: no encuentro ASANA_TOKEN; no se actualizará Asana.")
        return False
    if not ASANA_TASK_GID:
        print("AVISO: falta ASANA_TASK_GID; no se actualizará Asana.")
        return False
    url = f"https://app.asana.com/api/1.0/tasks/{ASANA_TASK_GID}"
    # `notes` sustituye íntegramente la descripción anterior de la tarea.
    # De este modo Asana conserva únicamente el informe de la última ejecución.
    r = httpx.put(url, headers=headers, json={"data": {"notes": text}}, timeout=30)
    r.raise_for_status()
    return True


def _asana_authenticated_user_gid(headers):
    r = httpx.get(
        "https://app.asana.com/api/1.0/users/me",
        headers=headers,
        params={"opt_fields": "gid"},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["data"]["gid"]


def _asana_ensure_notification_follower(headers):
    """Asegura que Armando siga la tarea para que el @mention genere aviso."""
    if not ASANA_MENTION_USER_GID:
        raise RuntimeError("Falta ASANA_MENTION_USER_GID en .env")

    task_url = f"https://app.asana.com/api/1.0/tasks/{ASANA_TASK_GID}"
    r = httpx.get(
        task_url,
        headers=headers,
        params={"opt_fields": "followers.gid"},
        timeout=30,
    )
    r.raise_for_status()
    followers = {x.get("gid") for x in r.json().get("data", {}).get("followers", [])}
    if ASANA_MENTION_USER_GID in followers:
        return False

    r = httpx.post(
        f"{task_url}/addFollowers",
        headers=headers,
        json={"data": {"followers": [ASANA_MENTION_USER_GID]}},
        timeout=30,
    )
    r.raise_for_status()
    # Asana recomienda esperar unos segundos tras añadir un follower antes del @mention.
    time.sleep(3)
    return True


def _asana_delete_previous_auto_comments(headers):
    """Borra comentarios anteriores creados por esta misma automatización."""
    me_gid = _asana_authenticated_user_gid(headers)
    url = f"https://app.asana.com/api/1.0/tasks/{ASANA_TASK_GID}/stories"
    params = {
        "limit": 100,
        "opt_fields": "gid,resource_subtype,text,created_by.gid",
    }
    to_delete = []
    while True:
        r = httpx.get(url, headers=headers, params=params, timeout=30)
        r.raise_for_status()
        payload = r.json()
        for story in payload.get("data", []):
            if story.get("resource_subtype") != "comment_added":
                continue
            if (story.get("created_by") or {}).get("gid") != me_gid:
                continue
            if ASANA_AUTO_COMMENT_MARKER not in (story.get("text") or ""):
                continue
            to_delete.append(story["gid"])

        next_page = payload.get("next_page") or {}
        offset = next_page.get("offset")
        if not offset:
            break
        params["offset"] = offset

    for story_gid in to_delete:
        d = httpx.delete(
            f"https://app.asana.com/api/1.0/stories/{story_gid}",
            headers=headers,
            timeout=30,
        )
        d.raise_for_status()
    return len(to_delete)


def asana_replace_alert_comment(text):
    """Deja un único comentario automático, menciona a Armando y fuerza notificación."""
    headers = _asana_headers()
    if not headers:
        print("AVISO: no encuentro ASANA_TOKEN; no se creará comentario en Asana.")
        return False
    if not ASANA_TASK_GID:
        print("AVISO: falta ASANA_TASK_GID; no se creará comentario en Asana.")
        return False

    _asana_ensure_notification_follower(headers)
    deleted = _asana_delete_previous_auto_comments(headers)

    safe_marker = html.escape(ASANA_AUTO_COMMENT_MARKER)
    safe_text = html.escape(text)
    html_text = (
        f'<body><a data-asana-gid="{ASANA_MENTION_USER_GID}"></a> '
        f'{safe_marker}.<br/>Este es el resultado de la última ejecución.<br/><br/>'
        f'{safe_text}</body>'
    )
    r = httpx.post(
        f"https://app.asana.com/api/1.0/tasks/{ASANA_TASK_GID}/stories",
        headers=headers,
        json={"data": {"html_text": html_text}},
        timeout=30,
    )
    r.raise_for_status()
    print(f"Comentario de Asana actualizado · anteriores borrados: {deleted}.")
    return True

def report_text(report, totals, plan):
    now = datetime.now().strftime("%d/%m/%Y %H:%M")
    lines = [
        f"CAPTACIÓN {now}",
        f"- Búsquedas: {totals['busquedas_ok']}/{totals['busquedas']} completadas",
        f"- Encontrados Cádiz: {totals['inmuebles_unicos_cadiz']}",
        f"- Nuevos: {len(plan['creates'])}",
        f"- Existentes: {plan['existing_count']}",
        f"- Actualizados: {len(plan['updates'])}",
        f"- Fuera de Cádiz descartados: {sum(x.get('descartados_provincia', 0) for x in report)}",
        f"- Errores: {totals['busquedas_error']}",
        "",
        "PORTALES",
    ]
    configured = {}
    completed = {}
    for x in report:
        configured[x["portal"]] = configured.get(x["portal"], 0) + 1
        if x["status"] == "OK":
            completed[x["portal"]] = completed.get(x["portal"], 0) + 1
    for portal in sorted(configured):
        pp = plan["per_portal"].get(portal, {})
        lines.append(
            f"- {portal}: {completed.get(portal,0)}/{configured[portal]} · "
            f"encontrados Cádiz {pp.get('encontrados',0)} · nuevos {pp.get('nuevos',0)}"
        )
    errors = [x for x in report if x["status"] != "OK"]
    if errors:
        lines += ["", "ERRORES"]
        for x in errors:
            reason = str(x.get("error", "Error no especificado")).replace("\n", " ")[:180]
            lines.append(f"- {x['portal']} / {x['clave']}: {reason}")
    return "\n".join(lines)

# ===== ADAPTADORES FASE 2 VALIDADOS =====

def safe_text(locator):
    try:
        return " ".join(locator.inner_text(timeout=2500).split())
    except Exception:
        return ""

def extract_hipoges(page, search):
    out = []
    cards = page.locator("init-asset-card")
    seen = set()
    for i in range(cards.count()):
        card = cards.nth(i)
        link = card.locator('a[href^="/es/detail/"]').first
        if not link.count():
            continue
        href = link.get_attribute("href") or ""
        url = canonical_url(href, page.url)
        if url in seen:
            continue
        seen.add(url)
        text = safe_text(card)
        ref = urlparse(url).path.rstrip("/").split("/")[-1]
        title = safe_text(card.locator("h2").first)
        out.append(make_item(search, url, ref, title, text))
    return out

def extract_unicaja_current(page, search):
    out = []
    cards = page.locator("div.contenedorPromocion")
    seen = set()
    for i in range(cards.count()):
        card = cards.nth(i)
        a = card.locator('a[href*="fichainmueble.do?referencia="]').first
        if not a.count():
            continue
        href = a.get_attribute("href") or ""
        url = canonical_url(href, page.url)
        if url in seen:
            continue
        seen.add(url)
        qs = parse_qs(urlparse(url).query)
        ref = (qs.get("referencia") or [""])[0]
        text = safe_text(card)
        title = safe_text(card.locator("h3").first)
        if not title:
            title = text[:180]
        out.append(make_item(search, url, ref, title, text))
    return out

def scrape_unicaja(page, search):
    page.goto(search["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2500)
    all_items = {}

    body = safe_text(page.locator("body"))
    m = re.search(r"Página\s+\d+\s*/\s*(\d+)", body, re.I)
    total = int(m.group(1)) if m else 1
    total = min(total, 50)

    for n in range(1, total + 1):
        if n > 1:
            try:
                page.evaluate(
                    """n => {
                        const p = document.querySelector('#campoOcultoPagina');
                        const q = document.querySelector('#campoOcultoPaginando');
                        const f = document.querySelector('form[id^="pag"]');
                        if (!p || !q || !f) throw new Error('Formulario de paginación no encontrado');
                        p.value = n;
                        q.value = 'true';
                        f.submit();
                    }""",
                    n,
                )
            except Exception:
                pass
            try:
                page.wait_for_load_state("domcontentloaded", timeout=30000)
            except Exception:
                pass
            page.wait_for_timeout(1800)

        for item in extract_unicaja_current(page, search):
            all_items[item["url"]] = item

    return list(all_items.values())

def extract_eactivos(page, search):
    out = []
    cards = page.locator(".liquidation-card.card[data-liquidation]")
    seen = set()
    for i in range(cards.count()):
        card = cards.nth(i)
        ref = card.get_attribute("data-liquidation") or ""
        a = card.locator(".card-title a[href]").first
        if not a.count():
            continue
        url = canonical_url(a.get_attribute("href") or "", page.url)
        if url in seen:
            continue
        seen.add(url)
        text = safe_text(card)
        title = safe_text(a)
        out.append(make_item(search, url, ref, title, text))
    return out

def extract_retama(page, search):
    out = []
    cards = page.locator("#ResultsItems > li")
    seen = set()
    for i in range(cards.count()):
        card = cards.nth(i)
        a = card.locator('a[href*="Pisos-"], a[href*="Casas-"], a[href*="Chalets-"], a[href*="Locales-"]').first
        if not a.count():
            a = card.locator("a[href]").first
        if not a.count():
            continue
        url = canonical_url(a.get_attribute("href") or "", page.url)
        if url in seen:
            continue
        seen.add(url)
        text = safe_text(card)
        m = re.search(r"-(\d+)\.aspx$", urlparse(url).path, re.I)
        ref = m.group(1) if m else urlparse(url).path.rstrip("/").split("/")[-1]
        title = safe_text(card.locator("h3").first)
        out.append(make_item(search, url, ref, title, text))
    return out

def extract_iag(page, search):
    out = []
    cards = page.locator(".lot-card")
    seen = set()
    for i in range(cards.count()):
        card = cards.nth(i)
        a = card.locator("a.lot-card__view-btn[href], a.lot-card__image[href]").first
        if not a.count():
            continue
        url = canonical_url(a.get_attribute("href") or "", page.url)
        if url in seen:
            continue
        seen.add(url)
        text = safe_text(card)
        title = safe_text(card.locator(".lot-card__title").first)
        # Referencia estable de listado: último slug. En la fase final podremos
        # enriquecer con finca registral si la ficha la expone.
        ref = urlparse(url).path.rstrip("/").split("/")[-1]
        out.append(make_item(search, url, ref, title, text))
    return out

def scrape_boe(page, search):
    # La URL maestra es el portal. Aplicamos únicamente los dos criterios globales:
    # inmuebles activos + provincia Cádiz, usando el enlace oficial que la propia web genera.
    page.goto(search["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2000)
    area = page.locator('area[title^="Cádiz ("]').first
    if not area.count():
        raise RuntimeError("No encuentro el enlace oficial de Cádiz en BOE")
    filtered = urljoin(page.url, area.get_attribute("href") or "")
    page.goto(filtered, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2500)

    # Guardamos primero las fichas del listado. Al estar ya dentro del resultado
    # oficial de Cádiz no exigimos que cada fila vuelva a imprimir la provincia.
    raw = {}
    expected_total = None
    visited_pages = set()

    for _ in range(50):
        signature = page.url + "|" + safe_text(page.locator("body"))[:500]
        if signature in visited_pages:
            break
        visited_pages.add(signature)

        body = safe_text(page.locator("body"))
        mtotal = re.search(r"Resultados\s+\d+\s+a\s+\d+\s+de\s+(\d+)", body, re.I)
        if mtotal:
            expected_total = int(mtotal.group(1))

        links = page.locator('a[href*="SUB-"], a[href*="idSub="], a[href*="id=SUB-"]')
        for i in range(links.count()):
            a = links.nth(i)
            href = a.get_attribute("href") or ""
            text = safe_text(a)
            m = re.search(r"(SUB-[A-Z]+-\d{4}-[A-Z0-9]+)", f"{href} {text}", re.I)
            if not m:
                continue
            ref = m.group(1).upper()
            url = canonical_url(href, page.url)
            parent = a.locator(
                "xpath=ancestor::li[1] | ancestor::tr[1] | "
                "ancestor::div[contains(@class,'resultado')][1]"
            ).first
            ptext = safe_text(parent) if parent.count() else text
            raw[ref] = {"url": url, "ref": ref, "title": text or ref, "text": ptext}

        if expected_total is not None and len(raw) >= expected_total:
            break

        next_link = page.locator(
            'a[rel="next"], a[title*="siguiente" i], '
            'a:has-text("Siguiente"), input[type="submit"][value*="Siguiente" i]'
        ).first
        if not next_link.count() or not next_link.is_visible():
            break
        before = page.url
        next_link.click(timeout=10000)
        try:
            page.wait_for_load_state("domcontentloaded", timeout=30000)
        except Exception:
            pass
        page.wait_for_timeout(1500)
        if page.url == before and signature == page.url + "|" + safe_text(page.locator("body"))[:500]:
            break

    # Enriquecemos cada resultado desde su ficha. Esto permite obtener el municipio,
    # necesario ahora que la captación se limita a las poblaciones configuradas.
    out = []
    detail = page.context.new_page()
    try:
        for row in raw.values():
            detail_text = ""
            try:
                detail.goto(row["url"], wait_until="domcontentloaded", timeout=60000)
                detail.wait_for_timeout(700)
                detail_text = safe_text(detail.locator("body"))[:12000]
            except Exception:
                pass
            item = make_item(
                search, row["url"], row["ref"], row["title"],
                f"{row['text']} {detail_text}",
            )
            item["cadiz_ok"] = True  # la fuente es el filtro provincial oficial
            out.append(item)
    finally:
        detail.close()

    if expected_total is not None and len(raw) < expected_total:
        raise RuntimeError(f"BOE incompleto: extraídos {len(raw)} de {expected_total} resultados")
    return out

def scrape_generic(page, search, extractor):
    page.goto(search["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3000)
    scroll_until_stable(page, max_rounds=8)
    return extractor(page, search)

# ===== VIASUBASTA VALIDADO =====

def find_active_container(page):
    containers = page.locator(".subastas-listado[id]")
    best = None
    best_count = -1

    for i in range(containers.count()):
        c = containers.nth(i)
        try:
            count = c.locator('div[onclick*="verSubasta("]').count()
            visible = c.is_visible()
        except Exception:
            continue

        # Priorizamos el contenedor visible con resultados.
        score = count + (10000 if visible else 0)
        if count > 0 and score > best_count:
            best = c
            best_count = score

    if best is None:
        raise RuntimeError("No encuentro el listado activo de ViaSubasta")

    cid = best.get_attribute("id") or ""
    if not cid.endswith("subastas-listado"):
        raise RuntimeError(f"ID inesperado del listado: {cid}")

    prefix = cid[:-len("subastas-listado")]
    fn = prefix + "verPaginaPaginado"
    return best, fn

def page_ids(container):
    ids = []
    cards = container.locator('div[onclick*="verSubasta("]')
    for i in range(cards.count()):
        onclick = cards.nth(i).get_attribute("onclick") or ""
        m = re.search(r"verSubasta\((\d+),", onclick)
        if m:
            ids.append(m.group(1))
    return ids

def total_pages(page, fn):
    links = page.locator(f'a.page-link[href*="{fn}("]')
    nums = []
    for i in range(links.count()):
        txt = safe_text(links.nth(i))
        href = links.nth(i).get_attribute("href") or ""
        if txt.isdigit():
            nums.append(int(txt))
        for m in re.finditer(r"\((\d+)\)", href):
            nums.append(int(m.group(1)))
    return max(nums) if nums else 1

def extract_cards(container, search):
    out = []
    seen = set()
    cards = container.locator('div[onclick*="verSubasta("]')

    for i in range(cards.count()):
        card = cards.nth(i)
        onclick = card.get_attribute("onclick") or ""
        m = re.search(r"verSubasta\((\d+),\s*'([^']+)'", onclick)
        if not m:
            continue

        numeric_id, slug = m.group(1), m.group(2)
        url = f"https://www.viasubasta.com/web/guest/detalle-subasta/-/s/subastas/{slug}/{numeric_id}"
        url = canonical_url(url, "https://www.viasubasta.com/")

        if url in seen:
            continue
        seen.add(url)

        text = safe_text(card)
        title = safe_text(card.locator("h2").first)

        rm = re.match(r"([A-Z]{1,3}\d?\.\d+)", title.strip(), re.I)
        auction_ref = rm.group(1).upper() if rm else ""
        # IMPORTANTE: una misma subasta (p.ej. S1.637) puede contener muchos lotes.
        # El ID interno de ViaSubasta identifica de forma única cada ficha/lote.
        ref = numeric_id
        if auction_ref:
            text = f"{text} | Subasta {auction_ref}"
        out.append(make_item(search, url, ref, title, text))

    return out

def goto_page(page, container, fn, n):
    before = page_ids(container)

    exists = page.evaluate("(name) => typeof window[name] === 'function'", fn)
    if not exists:
        raise RuntimeError(f"No existe la función de paginación correcta: {fn}")

    page.evaluate("(args) => window[args.fn](args.page)", {"fn": fn, "page": n})

    changed = False
    for _ in range(40):
        page.wait_for_timeout(350)
        after = page_ids(container)
        if after and after != before:
            changed = True
            break

    if not changed:
        raise RuntimeError(
            f"La página {n} no cambió los resultados. "
            f"IDs anteriores: {before[:4]}"
        )

def scrape_viasubasta_validated(page, search):
    print(f"\n{search['clave']}")
    print(search["url"])

    page.goto(search["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)

    container, fn = find_active_container(page)
    total = min(total_pages(page, fn), 80)

    print(f"Función correcta: {fn}")
    print(f"Páginas detectadas: {total}")

    all_items = {}
    page_debug = []

    for n in range(1, total + 1):
        if n > 1:
            goto_page(page, container, fn, n)

        items = extract_cards(container, search)
        ids = page_ids(container)

        new_count = 0
        for item in items:
            if item["url"] not in all_items:
                new_count += 1
            all_items[item["url"]] = item

        print(
            f"  página {n}/{total}: "
            f"{len(items)} tarjetas · {new_count} nuevas · "
            f"{len(all_items)} acumuladas"
        )
        page_debug.append({
            "pagina": n,
            "ids": ids,
            "tarjetas": len(items),
            "nuevas": new_count,
            "acumuladas": len(all_items),
        })

    return list(all_items.values()), page_debug

# ===== SUBASTIC VALIDADO =====

def subastic_extract(page, search):
    """
    Busca enlaces reales de ficha /bien/... una vez dentro de Cádiz.
    Solo toma el texto del contenedor cercano al enlace, no el body completo.
    """
    items = {}
    links = page.locator('a[href*="/bien/"]')

    for i in range(links.count()):
        a = links.nth(i)
        href = a.get_attribute("href") or ""
        if "/bien/" not in href:
            continue

        url = canonical_url(urljoin(page.url, href), page.url)
        if url in items:
            continue

        text = ""
        # Intentar quedarse con la tarjeta inmediata.
        for xpath in [
            "xpath=ancestor::article[1]",
            "xpath=ancestor::li[1]",
            "xpath=ancestor::div[contains(@class,'card')][1]",
            "xpath=ancestor::div[contains(@class,'shadow')][1]",
        ]:
            try:
                loc = a.locator(xpath).first
                if loc.count():
                    candidate = safe_text(loc)
                    if candidate and len(candidate) < 3500:
                        text = candidate
                        break
            except Exception:
                pass

        if not text:
            text = safe_text(a)

        # ID oficial de subasta si aparece en URL/texto.
        m = re.search(r"(SUB-[A-Z]+-\d{4}-[A-Z0-9]+)", f"{url} {text}", re.I)
        if m:
            ref = m.group(1).upper()
        else:
            # Fallback: slug de la ficha, estable mientras la URL sea estable.
            ref = urlparse(url).path.rstrip("/").split("/")[-1]

        title = safe_text(a)[:300] or ref
        item = make_item(search, url, ref, title, text)

        # Como la página ya debe estar filtrada a Cádiz, aceptamos la ficha
        # únicamente si Cádiz se puede inferir del propio texto/URL.
        if item.get("cadiz_ok"):
            items[url] = item

    return list(items.values())

def scrape_subastic_validated(page, search):
    print("\nSUBASTIC")
    print(search["url"])

    page.goto(search["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2500)

    # Entrar específicamente en la provincia de Cádiz usando el enlace de la propia web.
    cadiz = page.locator('a[href*="subastas-en-cadiz-provincia"]').first
    if not cadiz.count():
        raise RuntimeError("No encuentro el enlace provincial de Cádiz en Subastic")

    cadiz_url = urljoin(page.url, cadiz.get_attribute("href") or "")
    print("URL Cádiz:", cadiz_url)

    page.goto(cadiz_url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2500)

    all_items = {}
    fingerprints = set()
    page_no = 1

    while page_no <= 50:
        # Scroll suave por lazy-loading.
        for _ in range(5):
            page.mouse.wheel(0, 1500)
            page.wait_for_timeout(500)

        current = subastic_extract(page, search)
        for item in current:
            all_items[item["url"]] = item

        print(f"  página {page_no}: {len(current)} fichas · {len(all_items)} acumuladas")

        # Buscar siguiente página.
        candidates = [
            page.locator('a[rel="next"]').first,
            page.get_by_role("link", name=re.compile(r"^(siguiente|next)$", re.I)).first,
            page.locator('a:has-text("Siguiente")').first,
            page.locator('button:has-text("Siguiente")').first,
        ]

        next_loc = None
        for c in candidates:
            try:
                if c.count() and c.is_visible() and c.is_enabled():
                    next_loc = c
                    break
            except Exception:
                continue

        if next_loc is None:
            break

        before = page.url + "|" + "|".join(sorted(all_items.keys())[-5:])
        try:
            next_loc.click(timeout=10000)
            page.wait_for_timeout(1800)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=15000)
            except Exception:
                pass
        except Exception:
            break

        after = page.url
        if after == before.split("|", 1)[0]:
            # Si la URL no cambia, comprobamos si las fichas cambian.
            sample = tuple(sorted(x["url"] for x in subastic_extract(page, search))[:5])
            if sample in fingerprints:
                break
            fingerprints.add(sample)

        page_no += 1

    return list(all_items.values())

# ===== AIRTABLE EXTERNA VALIDADO =====


def airtable_external_visible_rows(page):
    return page.evaluate("""() => {
        const out = [];
        const left = [...document.querySelectorAll('.dataRow.leftPane[data-rowid]')];
        for (const l of left) {
            const rid = l.getAttribute('data-rowid');
            const r = document.querySelector('.dataRow.rightPane[data-rowid="' + rid + '"]');
            const link = l.querySelector('a[data-testid="expandRowWrapper"]');
            out.push({
                rid,
                left: (l.innerText || '').trim().replace(/\\s+/g,' '),
                right: r ? (r.innerText || '').trim().replace(/\\s+/g,' ') : '',
                href: link ? link.href : ''
            });
        }
        return out;
    }""")


def airtable_external_item(search, row):
    text = f"{row.get('left','')} {row.get('right','')}".strip()
    refm = re.search(r"\bTRI-\d+\b", text, re.I)
    ref = refm.group(0).upper() if refm else row.get("rid", "")
    # El enlace de expansión es estable para la fila pública. Si no está disponible,
    # la propia fila (TRI-...) sigue dando una referencia estable.
    url = row.get("href") or f"{search['url']}#row={row.get('rid','')}"
    item = make_item(search, url, ref, ref, text)
    return item if item.get("cadiz_ok") else None


def scrape_airtable_externa_validated(page, search):
    page.goto(search["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(6000)

    seen_rows = {}
    stable = 0

    # La vista pública de Airtable está virtualizada. El recorrido que se validó
    # correctamente usa wheel sobre la cuadrícula y después PageDown/End.
    for step in range(1, 220):
        current = airtable_external_visible_rows(page)
        before = len(seen_rows)
        for row in current:
            seen_rows[row["rid"]] = row

        stable = stable + 1 if len(seen_rows) == before else 0
        page.mouse.move(1100, 600)
        page.mouse.wheel(0, 850)
        page.wait_for_timeout(220)

        if stable >= 40:
            break

    try:
        rowloc = page.locator(".dataRow.rightPane[data-rowid]").first
        if rowloc.count():
            rowloc.click(position={"x": 20, "y": 20}, timeout=3000)
    except Exception:
        pass

    stable = 0
    for _ in range(120):
        before = len(seen_rows)
        for row in airtable_external_visible_rows(page):
            seen_rows[row["rid"]] = row
        stable = stable + 1 if len(seen_rows) == before else 0
        page.keyboard.press("PageDown")
        page.wait_for_timeout(230)
        if stable >= 35:
            break

    try:
        page.keyboard.press("End")
        page.wait_for_timeout(1800)
        for row in airtable_external_visible_rows(page):
            seen_rows[row["rid"]] = row
    except Exception:
        pass

    # Salvaguarda: en la validación este recorrido vio miles de filas. Si en una
    # ejecución solo vemos unas pocas, no afirmamos que la búsqueda se completó.
    if len(seen_rows) < 30:
        raise RuntimeError(
            f"Airtable externa: recorrido no exhaustivo; solo {len(seen_rows)} filas visibles"
        )

    items = {}
    for row in seen_rows.values():
        item = airtable_external_item(search, row)
        if item:
            items[item["id_unico"]] = item

    return list(items.values())




# ===== SUBASTAFÁCIL VALIDADO =====

def extract_subastafacil(page, search):
    """
    Extrae únicamente fichas reales /propiedad/<ID>.
    La referencia estable es el ID numérico de SubastaFácil.
    """
    items = {}
    links = page.locator('a[href*="/propiedad/"]')

    for i in range(links.count()):
        a = links.nth(i)
        href = a.get_attribute("href") or ""
        m = re.search(r"/propiedad/(\d+)", href)
        if not m:
            continue

        ref = m.group(1)
        url = canonical_url(href, page.url)

        # Obtener el contenedor de la tarjeta, evitando texto global de la página.
        text = ""
        for xp in (
            "xpath=ancestor::article[1]",
            "xpath=ancestor::li[1]",
            "xpath=ancestor::div[contains(@class,'card')][1]",
            "xpath=ancestor::div[contains(@class,'group')][1]",
            "xpath=ancestor::div[1]",
        ):
            try:
                node = a.locator(xp).first
                if node.count():
                    candidate = safe_text(node)
                    if 20 < len(candidate) < 4000:
                        text = candidate
                        break
            except Exception:
                pass

        if not text:
            text = safe_text(a)

        # Refuerza la referencia si la tarjeta la muestra.
        rm = re.search(r"(?:N[ºo°]\s*de\s*referencia\s*)?#\s*(\d+)", text, re.I)
        if rm:
            ref = rm.group(1)

        title = safe_text(a) or f"Subasta {ref}"
        item = make_item(search, url, ref, title, text)

        # El adaptador solo guarda fichas inequívocamente Cádiz.
        if not item.get("cadiz_ok"):
            continue

        # Esta fuente es inequívocamente de subastas.
        item["clasificacion_activo"] = "SUBASTA"
        items[item["id_unico"]] = item

    return list(items.values())


def scrape_subastafacil_validated(page, search):
    """
    Usa la URL de resultados de Cádiz validada en la prueba del 26/08/2026.
    Se solicitan 48 resultados por página para reducir paginación.
    """
    base_url = (
        "https://www.subastafacil.com/buscador"
        "?provinces%5B0%5D=C%C3%A1diz&per_page=48&page=1"
    )

    page.goto(base_url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3000)
    scroll_until_stable(page, max_rounds=6)

    all_items = {}

    # Detectar número total de páginas desde el propio HTML.
    body = safe_text(page.locator("body"))
    m = re.search(r"P[aá]gina\s+\d+\s*/\s*(\d+)", body, re.I)
    total_pages = int(m.group(1)) if m else 1
    total_pages = max(1, min(total_pages, 50))

    for n in range(1, total_pages + 1):
        if n > 1:
            u = (
                "https://www.subastafacil.com/buscador"
                f"?provinces%5B0%5D=C%C3%A1diz&per_page=48&page={n}"
            )
            page.goto(u, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2200)
            scroll_until_stable(page, max_rounds=5)

        current = extract_subastafacil(page, search)
        for item in current:
            all_items[item["id_unico"]] = item

        print(
            f"  SubastaFácil página {n}/{total_pages}: "
            f"{len(current)} Cádiz · {len(all_items)} acumulados"
        )

    if not all_items:
        raise RuntimeError("SubastaFácil: no se detectaron fichas /propiedad/<ID> en Cádiz")

    return list(all_items.values())



# ---------------------------------------------------------------------------
# EJECUCIÓN UNIFICADA
# ---------------------------------------------------------------------------

VERSION = "2026.09.16.1-asana-alerta-portable"
OUT = BASE_DIR / "logs_captacion"


PORTALES_FASE2_SEGUROS = {
    "Hipoges",
    "Unicaja Inmuebles",
    "eActivos",
    "IAG Auction",
    "Retama Real Estate",
    "BOE Subastas",
}

PENDIENTES = {
    "Idealista": "MANUAL / bloqueo anti-bot (8 búsquedas); no se fuerza",
    "AlertaSubastas": "MANUAL: acceso no automatizable de forma fiable",
    "MapaSubastas": "MANUAL: acceso no automatizable de forma fiable",
    "Brikex": "DESCARTADO",
    "InfoSubasta": "DESCARTADO",
    "Seguridad Social": "DESCARTADO: URL configurada no operativa",
    "Diglo": "DESCARTADO: URL no operativa",
}

# Los 3 primeros se cubren mediante la tarea diaria de ChatGPT; el resto están descartados.
EXCLUIDOS_LOCAL = set(PENDIENTES)


def all_active_searches(records):
    out = []
    for r in records:
        f = r.get("fields", {})
        if not f.get("Activa"):
            continue
        portal = str(f.get("Portal", "")).strip()
        url = str(f.get("Búsqueda exacta", "")).strip()
        if not portal or not url:
            continue
        if portal in EXCLUIDOS_LOCAL:
            continue
        out.append({
            "record_id": r.get("id"),
            "clave": f.get("Clave búsqueda", ""),
            "portal": portal,
            "url": url,
            "tipo_busqueda": f.get("Tipo", ""),
        })
    out.sort(key=lambda x: (x["portal"], x["clave"]))
    return out


# ===== FOTOCASA VALIDADO: ESTADO INTERNO + PAGINACIÓN REAL =====
def fotocasa_page_url_v5(base_url, page_no):
    p = urlparse(base_url)
    path = p.path.rstrip("/")
    path = re.sub(r"/l/\d+$", "/l", path)
    if page_no > 1:
        if path.endswith("/l"):
            path = f"{path}/{page_no}"
        else:
            raise RuntimeError(f"URL Fotocasa inesperada, no termina en /l: {base_url}")
    return urlunparse((p.scheme, p.netloc, path, p.params, p.query, p.fragment))


def fotocasa_read_initial_props(page):
    loc = page.locator('script#__initial_props__[type="application/json"]')
    if not loc.count():
        raise RuntimeError("Fotocasa: no encuentro __initial_props__")
    raw = loc.first.text_content(timeout=5000)
    if not raw:
        raise RuntimeError("Fotocasa: __initial_props__ vacío")
    return json.loads(raw)


def fotocasa_feature_value(features, key):
    if isinstance(features, dict):
        v = features.get(key)
        return v if isinstance(v, (int, float)) else None
    if isinstance(features, list):
        for f in features:
            if isinstance(f, dict) and str(f.get("key", "")).lower() == key.lower():
                return f.get("value")
    return None


def fotocasa_type_label(row):
    mapping = {
        "INTERMEDIATE_FLOOR": "Piso", "APARTMENT": "Apartamento",
        "PENTHOUSE": "Ático", "DUPLEX": "Dúplex", "HOUSE": "Casa",
        "CHALET": "Chalet", "TERRACED_HOUSE": "Chalet adosado",
        "GARAGE": "Garaje", "STORAGE_ROOM": "Trastero",
        "COMMERCIAL_PREMISES": "Local", "LAND": "Terreno",
        "INDUSTRIAL_BUILDING": "Nave", "HOMES": "Vivienda",
    }
    for key in ("propertySubtype", "propertyType"):
        v = row.get(key)
        if isinstance(v, str) and v.upper() in mapping:
            return mapping[v.upper()]
    return ""


def fotocasa_build_text(row):
    parts = []
    loc = row.get("location")
    if isinstance(loc, dict):
        for k in ("address", "zone", "municipality", "locality"):
            if loc.get(k):
                parts.append(str(loc[k]))
    elif loc:
        parts.append(str(loc))
    if row.get("isOccupied"):
        parts.append("Ocupado")
    if row.get("isRentedWithTenants"):
        parts.append("Alquilado con inquilinos")
    if row.get("isAuctioned"):
        parts.append("Subasta")
    price = row.get("price")
    if isinstance(price, dict) and price.get("amount") is not None:
        parts.append(f"{price['amount']} €")
    elif row.get("rawPrice") is not None:
        parts.append(f"{row['rawPrice']} €")
    surface = fotocasa_feature_value(row.get("features"), "surface")
    if surface:
        parts.append(f"{surface} m²")
    if row.get("description"):
        parts.append(str(row["description"])[:1200])
    return " ".join(parts)


def fotocasa_extract_state(search, data, current_url):
    try:
        result = data["initialSearch"]["result"]
    except Exception as e:
        raise RuntimeError("Fotocasa: no encuentro initialSearch.result") from e
    v2 = result.get("resultsV2") or {}
    rows = v2.get("items") or result.get("realEstates") or []
    items = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        ref = row.get("propertyId") or row.get("id")
        if ref is None:
            continue
        ref = str(ref)
        m = re.search(r"(\d{6,})", ref)
        if m:
            ref = m.group(1)
        detail = row.get("detailUrl") or row.get("detail") or row.get("detailWithParams")
        if not detail:
            continue
        url = canonical_url(detail, current_url)
        text = fotocasa_build_text(row)
        loc = row.get("location")
        title = ""
        if isinstance(loc, dict):
            title = loc.get("address") or loc.get("zone") or loc.get("locality") or ""
        elif loc:
            title = str(loc)
        item = make_item(search, url, ref, title, text)
        price = row.get("price")
        if isinstance(price, dict) and price.get("amount") is not None:
            item["precio"] = float(price["amount"])
        elif row.get("rawPrice") is not None:
            item["precio"] = float(row["rawPrice"])
        surface = fotocasa_feature_value(row.get("features"), "surface")
        if surface is not None:
            item["superficie_m2"] = float(surface)
        typ = fotocasa_type_label(row)
        if typ:
            item["tipo_activo"] = typ
        if row.get("isOccupied"):
            item["clasificacion_activo"] = "OKU"
        elif row.get("isRentedWithTenants"):
            item["clasificacion_activo"] = "ALK"
        elif row.get("isAuctioned"):
            item["clasificacion_activo"] = "SUBASTA"
        elif "occupancyStatus=OCCUPIED" in search["url"]:
            item["clasificacion_activo"] = "OKU"
        if item.get("cadiz_ok"):
            items[item["id_unico"]] = item
    page_info = v2.get("page") or {}
    total = int(v2.get("totalItems") or result.get("count") or len(rows))
    size = int(page_info.get("size") or len(rows) or 30)
    return list(items.values()), {"total": total, "size": size, "rows": len(rows)}


def scrape_fotocasa_validated(page, search):
    all_items = {}
    page.goto(fotocasa_page_url_v5(search["url"], 1), wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2200)
    current, meta = fotocasa_extract_state(search, fotocasa_read_initial_props(page), page.url)
    for x in current:
        all_items[x["id_unico"]] = x
    total_pages = min(50, max(1, math.ceil(meta["total"] / max(1, meta["size"]))))
    for n in range(2, total_pages + 1):
        page.goto(fotocasa_page_url_v5(search["url"], n), wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2200)
        current, _ = fotocasa_extract_state(search, fotocasa_read_initial_props(page), page.url)
        for x in current:
            all_items[x["id_unico"]] = x
    if len(all_items) < meta["total"]:
        raise RuntimeError(f"Fotocasa incompleta: {len(all_items)}/{meta['total']} resultados")
    return list(all_items.values())


def scrape_unified(page, search):
    portal = search["portal"]

    if portal == "Fotocasa":
        return scrape_fotocasa_validated(page, search)

    if portal in PORTALES_FASE1:
        return scrape_search(page, search)

    if portal == "Hipoges":
        return scrape_generic(page, search, extract_hipoges)
    if portal == "Unicaja Inmuebles":
        return scrape_unicaja(page, search)
    if portal == "eActivos":
        return scrape_generic(page, search, extract_eactivos)
    if portal == "Retama Real Estate":
        return scrape_generic(page, search, extract_retama)
    if portal == "IAG Auction":
        return scrape_generic(page, search, extract_iag)
    if portal == "BOE Subastas":
        return scrape_boe(page, search)

    if portal == "ViaSubasta":
        # El adaptador devuelve (inmuebles, auditoría_de_paginación). El flujo
        # unificado debe recibir únicamente la lista de inmuebles.
        items, _page_debug = scrape_viasubasta_validated(page, search)
        return items
    if portal == "Subastic":
        return scrape_subastic_validated(page, search)
    if portal == "SubastaFácil":
        return scrape_subastafacil_validated(page, search)
    if portal == "Airtable externa":
        return scrape_airtable_externa_validated(page, search)

    if portal in PENDIENTES:
        raise RuntimeError(PENDIENTES[portal])

    raise RuntimeError("Portal sin adaptador validado: " + portal)


def _format_price_for_asana(value):
    if value is None or value == "":
        return "precio no disponible"
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return str(value)
    if amount.is_integer():
        return f"{int(amount):,}".replace(",", ".") + " €"
    whole, decimals = f"{amount:,.2f}".split(".")
    return whole.replace(",", ".") + "," + decimals + " €"


def unified_report_text(report, totals, plan):
    """Informe de Asana pensado para revisión comercial, no técnica."""
    lines = []

    if plan["creates"]:
        for item in plan["creates"]:
            poblacion = item.get("Ubicación") or "población sin identificar"
            precio = _format_price_for_asana(item.get("Precio"))
            enlace = item.get("URL anuncio") or "sin enlace"
            lines.append(f"Propiedad en {poblacion} por {precio} -> {enlace}")
    else:
        lines.append("No se han detectado nuevos inmuebles.")

    error_portals = sorted({r["portal"] for r in report if r["status"] != "OK"})
    if error_portals:
        lines += ["", "Páginas con error: " + ", ".join(error_portals)]
        lines.append("Si el error se repite durante unos días contactar con informática.")

    return "\n".join(lines)


# Execution is owned by servicio.py; this module only supplies parsers and migration reads.
