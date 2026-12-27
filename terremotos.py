import html, json, re, sys, time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

URL = "https://www.ign.es/ign/RssTools/sismologia.xml"
ESTADO = "sismos.json"

PLANTILLA = """<b>Terremoto de magnitud {magnitud}</b>

<b>Lugar:</b> {lugar}
<b>Fecha:</b> {fecha}
<b>Hora:</b> {hora}

<a href="{mapa}">🗺️ Ver en el mapa</a>
<a href="{enlace}">ℹ️ Ficha del IGN</a>

Fuente: Instituto Geográfico Nacional"""


def crear_mensaje(descripcion, enlace):
    d = re.search(
        r"magnitud ([\d.]+) en (.+?) en la fecha (\d{2}/\d{2}/\d{4} \d{1,2}:\d{2}:\d{2})"
        r".*?(-?[\d.]+),\s*(-?[\d.]+)", descripcion)
    if not d:
        return f'{html.escape(descripcion)}\n\n<a href="{html.escape(enlace)}">ℹ️ Ficha del IGN</a>'
    magnitud, lugar, momento, lat, lon = d.groups()

    # El IGN da la hora en UTC: se pasa a hora local
    canarias = float(lat) < 31 and float(lon) < -12
    utc = datetime.strptime(momento, "%d/%m/%Y %H:%M:%S").replace(tzinfo=timezone.utc)
    local = utc.astimezone(ZoneInfo("Atlantic/Canary" if canarias else "Europe/Madrid"))

    return PLANTILLA.format(
        magnitud=magnitud.replace(".", ","),
        lugar=html.escape(lugar),
        fecha=local.strftime("%d-%m-%Y"),
        hora=local.strftime("%H:%M") + (" (hora canaria)" if canarias else " (hora peninsular)"),
        mapa=f"https://www.google.com/maps?q={lat},{lon}",
        enlace=html.escape(enlace),
    )


def enviar_sismo(mensaje):
    """Envía un solo mensaje, sin vista previa de enlaces."""
    import requests
    from avisos import TOKEN, CANAL

    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage", timeout=30, data={
        "chat_id": CANAL,
        "text": mensaje,
        "parse_mode": "HTML",
        "link_preview_options": json.dumps({"is_disabled": True}),
    })
    if not r.ok:
        print("Error de Telegram:", r.status_code, r.text)
    return r.ok


def main():
    import feedparser, requests
    from avisos import limpiar

    r = requests.get(URL, timeout=30)
    r.raise_for_status()
    items = feedparser.parse(r.content).entries
    if not items:
        sys.exit("El RSS no trae datos")

    try:
        with open(ESTADO, encoding="utf-8") as f:
            vistos = json.load(f)
    except FileNotFoundError:
        # Primera vez: publica solo el más reciente y da el resto por vistos
        vistos = [i.get("link", "") for i in items[1:]]

    fallos = 0
    for item in reversed(items):  # del más antiguo al más nuevo
        clave = item.get("link", "")
        if clave in vistos:
            continue
        if enviar_sismo(crear_mensaje(limpiar(item.get("summary", "")), clave)):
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
