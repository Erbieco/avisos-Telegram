import hashlib, html, json, os, re, sys, time, unicodedata
import xml.etree.ElementTree as ET
import feedparser, requests

# ====== CONFIGURA AQUÍ ======
FUENTES = [
    {
        "url": "https://www.aemet.es/documentos_d/eltiempo/prediccion/avisos/rss/CAP_AFAZ711504_RSS.xml",
        "mapa": "https://www.aemet.es/es/eltiempo/prediccion/avisos?l=711504",
        # Se publica si aparece CUALQUIERA de estas frases
        "frases": ["nivel amarillo", "nivel naranja", "nivel rojo"],
        # Opcional: solo estas zonas, p. ej. ["Suroeste de A Coruña"]. Vacío = todas
        "zonas": [],
    },
]

# Negrita: <b>texto</b>
PLANTILLA = """<b>AEMET - Avisos de fenómenos meteorológicos adversos para el {zona}</b>

<b>Aviso:</b> {circulo} Nivel {nivel}
<b>Tipo de aviso:</b> {tipo}
<b>Zona:</b> {zona}
<b>Fecha de inicio:</b> {fecha_inicio}
<b>Fecha de fin:</b> {fecha_remate}
<b>Hora de inicio:</b> {hora_inicio}
<b>Hora de fin:</b> {hora_remate}{detalle}

{barra}
<b>INFORMACIÓN SOBRE EL TIPO DE AVISO:</b>

{explicacion}

<a href="{enlace}">🗺️ Ver el mapa del aviso</a>"""

ACTUE = "\n\n<b>ACTÚE SEGÚN LAS INDICACIONES DE LAS AUTORIDADES.</b>"

NIVELES = {
    "verde": ("🟢", "<b>Verde:</b> No existe ningún riesgo meteorológico."),
    "amarillo": ("🟡", "<b>Amarillo:</b> No existe riesgo meteorológico para la población en general aunque sí para alguna actividad concreta.\n<b>ESTÉ ATENTO</b> a la predicción meteorológica más actualizada. Algunas actividades al aire libre pueden verse alteradas." + ACTUE),
    "naranja": ("🟠", "<b>Naranja:</b> Existe un riesgo meteorológico importante (fenómenos meteorológicos no habituales y con cierto grado de peligro para las actividades usuales).\n<b>ESTÉ PREPARADO.</b> Tome precauciones y manténgase informado de la predicción meteorológica más actualizada. Las actividades al aire libre quedan suspendidas." + ACTUE),
    "rojo": ("🔴", "<b>Rojo:</b> El riesgo meteorológico es extremo (fenómenos meteorológicos no habituales, de intensidad excepcional y con un nivel de riesgo para la población muy alto).\n<b>TOME MEDIDAS PREVENTIVAS.</b> Manténgase informado de la predicción meteorológica más actualizada. Las actividades habituales quedan suspendidas. No viaje salvo que sea estrictamente necesario." + ACTUE),
}
# ============================


def leer_detalle(url):
    """Lee del archivo CAP de AEMET la descripción y la probabilidad."""
    if not url.endswith(".xml"):
        return "", ""
    ns = {"c": "urn:oasis:names:tc:emergency:cap:1.2"}
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        for info in ET.fromstring(r.content).findall("c:info", ns):
            if info.findtext("c:language", "", ns).startswith("es"):
                prob = ""
                for par in info.findall("c:parameter", ns):
                    if "probabilidad" in par.findtext("c:valueName", "", ns):
                        prob = par.findtext("c:value", "", ns)
                return info.findtext("c:description", "", ns).strip(), prob
    except (requests.RequestException, ET.ParseError) as e:
        print("No se pudo leer el detalle:", url, e)
    return "", ""


def crear_mensaje(titulo, descripcion, enlace, detalle="", probabilidad=""):
    nivel = re.search(r"nivel (verde|amarillo|naranja|rojo)", titulo, re.I)
    partes = [p.strip(" .") for p in titulo.split(". ")]
    momentos = re.findall(r"(\d{1,2}:\d{2}) (\d{2}-\d{2}-\d{4})", descripcion)
    if not (nivel and len(partes) >= 4 and len(momentos) >= 2):
        # Si AEMET cambia la redacción, se publica el texto original
        return (f"<b>{html.escape(titulo)}</b>\n\n{html.escape(descripcion[:1500])}"
                f'\n\n<a href="{html.escape(enlace)}">🗺️ Ver el aviso</a>')

    nivel = nivel.group(1).lower()
    circulo, explicacion = NIVELES[nivel]
    extra = ""
    if detalle:
        extra += f"\n\n<b>Descripción:</b> {html.escape(detalle[:1200])}"
    if probabilidad:
        extra += f"\n<b>Probabilidad:</b> {html.escape(probabilidad)}"

    return PLANTILLA.format(
        detalle=extra,
        circulo=circulo,
        barra={"verde": "🟩", "amarillo": "🟨", "naranja": "🟧", "rojo": "🟥"}[nivel] * 12,
        nivel=nivel,
        tipo=html.escape(partes[2]),
        zona=html.escape(". ".join(partes[3:])),
        hora_inicio=momentos[0][0],
        fecha_inicio=momentos[0][1],
        hora_remate=momentos[1][0],
        fecha_remate=momentos[1][1],
        explicacion=f"{circulo} {explicacion}",
        enlace=html.escape(enlace),
    )


TOKEN = os.environ["TELEGRAM_TOKEN"]
CANAL = os.environ["TELEGRAM_CANAL"]
ESTADO = "vistos.json"


def normalizar(texto):
    """Minúsculas y sin tildes, para comparar."""
    texto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def limpiar(texto):
    """Quita las etiquetas HTML."""
    return html.unescape(re.sub(r"<[^>]+>", " ", texto)).strip()


def enviar(mensaje):
    r = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CANAL, "text": mensaje, "parse_mode": "HTML",
              "link_preview_options": json.dumps({"is_disabled": True})},
        timeout=30,
    )
    if not r.ok:
        print("Error de Telegram:", r.status_code, r.text)
    return r.ok


def main():
    try:
        with open(ESTADO, encoding="utf-8") as f:
            vistos = json.load(f)
    except FileNotFoundError:
        vistos = []

    fallos = 0
    for fuente in FUENTES:
        try:
            r = requests.get(fuente["url"], timeout=30)
            r.raise_for_status()
        except requests.RequestException as e:
            print("No se pudo leer", fuente["url"], e)
            fallos += 1
            continue

        for item in feedparser.parse(r.content).entries:
            titulo = limpiar(item.get("title", ""))
            descripcion = limpiar(item.get("summary", ""))
            texto = normalizar(f"{titulo} {descripcion}")
            if not any(normalizar(f) in texto for f in fuente["frases"]):
                continue
            zonas = fuente.get("zonas")
            if zonas and not any(normalizar(z) in texto for z in zonas):
                continue

            detalle, probabilidad = leer_detalle(item.get("link", ""))
            clave = hashlib.sha256((texto + detalle).encode()).hexdigest()
            if clave in vistos:
                continue

            mensaje = crear_mensaje(titulo, descripcion, fuente.get("mapa") or item.get("link", ""), detalle, probabilidad)
            if enviar(mensaje):
                vistos.append(clave)
                time.sleep(3)
            else:
                fallos += 1

    with open(ESTADO, "w", encoding="utf-8") as f:
        json.dump(vistos[-2000:], f)

    if fallos:
        sys.exit(1)


if __name__ == "__main__":
    main()
