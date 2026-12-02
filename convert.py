import json
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit, urljoin

URL = (
    "https://wcf.tourinsoft.com/Syndication/3.0/cdt44/"
    "fe1d0351-e715-4163-8710-898a74aca525/"
    "Objects?$expand=MoyenCommunications"
)
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
    "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
}


def field(properties, name):
    if properties is None:
        return ""
    element = properties.find(f"d:{name}", NS)
    return (element.text or "").strip() if element is not None else ""


def contacts(entry):
    telephones = {}
    site = ""
    for link in entry.findall("atom:link", NS):
        if link.get("title") != "MoyenCommunications":
            continue
        for contact in link.findall("m:inline/atom:feed/atom:entry", NS):
            props = contact.find("atom:content/m:properties", NS)
            if props is None:
                continue
            valeur = field(props, "Coordonnees")
            code_element = props.find("d:Moyendecommunication/d:ThesCode", NS)
            code = (code_element.text or "").strip() if code_element is not None else ""
            if code in ("C1", "C6") and valeur:
                telephones.setdefault(code, valeur)
            if code == "C5" and valeur and not site:
                if not valeur.startswith(("http://", "https://")):
                    valeur = "https://" + valeur
                parsed = urlsplit(valeur)
                if parsed.scheme in ("http", "https") and parsed.netloc:
                    site = valeur
    return telephones.get("C1") or telephones.get("C6", ""), site


def fetch_entries():
    entries = []
    visited = set()
    url = URL
    while url:
        if url in visited:
            raise RuntimeError("Boucle de pagination : GeoJSON conservé.")
        visited.add(url)
        request = urllib.request.Request(url, headers={"User-Agent": "LA-Gourde-Carto/1.0"})
        with urllib.request.urlopen(request, timeout=60) as response:
            root = ET.fromstring(response.read())
            base = response.geturl()
        if root.tag != "{" + NS["atom"] + "}feed":
            raise RuntimeError("Réponse inattendue : GeoJSON conservé.")
        page = root.findall("atom:entry", NS)
        entries.extend(page)
        print(f"Page {len(visited)} : {len(page)} offres")
        next_link = root.find("atom:link[@rel='next']", NS)
        if next_link is not None:
            href = next_link.get("href")
            if not href:
                raise RuntimeError("Lien de pagination vide : GeoJSON conservé.")
            url = urljoin(base, href)
            if urlsplit(url).scheme != "https" or urlsplit(url).hostname != urlsplit(URL).hostname:
                raise RuntimeError("Lien de pagination inattendu : GeoJSON conservé.")
        else:
            url = None
    if not entries:
        raise RuntimeError("Flux vide : GeoJSON conservé.")
    return entries, len(visited)


def write_json(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def main():
    entries, pages = fetch_entries()
    features = []
    exclusions = []
    for entry in entries:
        props = entry.find("atom:content/m:properties", NS)
        name = field(props, "NomOffre") or field(props, "SyndicObjectName")
        object_id = field(props, "SyndicObjectID")
        lat_raw = field(props, "Latitude")
        lon_raw = field(props, "Longitude")
        reasons = []
        if props is None:
            reasons.append("Bloc de données absent")
        if not name:
            reasons.append("Nom absent")
        if not object_id:
            reasons.append("Identifiant absent")
        lat = lon = None
        if not lat_raw or not lon_raw:
            reasons.append("Coordonnées GPS manquantes")
        else:
            try:
                lat = float(lat_raw.replace(",", "."))
                lon = float(lon_raw.replace(",", "."))
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    reasons.append("Coordonnées GPS hors limites")
            except ValueError:
                reasons.append("Coordonnées GPS illisibles")
        if reasons:
            exclusions.append({
                "nom": name or entry.findtext("atom:title", default="", namespaces=NS),
                "id_tourinsoft": object_id,
                "commune": field(props, "Commune"),
                "latitude": lat_raw,
                "longitude": lon_raw,
                "motifs": reasons,
            })
            continue
        telephone, site = contacts(entry)
        fiche = {
            "name": name,
            "adresse": field(props, "Adresse"),
            "commune": field(props, "Commune"),
            "code_postal": field(props, "CodePostal"),
            "id_tourinsoft": object_id,
            "latitude": lat,
            "longitude": lon,
        }
        if telephone:
            fiche["telephone"] = telephone
        if site:
            fiche["site_internet"] = site
        fiche["lien_site"] = f"🌐 [[{site}|Site internet]]" if site else ""
        fiche["lien_itineraire"] = (
            f"➡️ [[https://www.google.com/maps/dir/"
            f"?api=1&destination={lat}%2C{lon}|M'y rendre]]"
        )
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": fiche,
        })
    rapport = {
        "pages_recuperees": pages,
        "offres_recuperees": len(entries),
        "offres_exportables": len(features),
        "offres_exclues": len(exclusions),
        "exclusions": exclusions,
    }
    print(json.dumps(rapport, ensure_ascii=False, indent=2))
    write_json("rapport_controle.json", rapport)
    if not features:
        raise RuntimeError("Aucun établissement géolocalisé : GeoJSON conservé.")
    write_json("la_gourde.geojson", {"type": "FeatureCollection", "features": features})
    print(f"{len(features)} établissements exportés")


if __name__ == "__main__":
    main()
