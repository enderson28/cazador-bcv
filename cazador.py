import os
import time
import re
import subprocess
import requests
import json
from bs4 import BeautifulSoup

# URLs de los Webhooks en Railway
URL_BOT_RAILWAY = os.getenv("URL_BOT_RAILWAY")
URL_BOT_RAILWAY_SECUNDARIO = os.getenv("URL_BOT_RAILWAY_SECUNDARIO")

CLAVE_SECRETA_BCV = os.getenv("CLAVE_SECRETA_BCV")

def obtener_tasa_bcv_bypass():
    print("🔍 Consultando la web del BCV directamente via curl (insecure)...")
    timestamp = int(time.time())
    target_url = f"https://www.bcv.org.ve/?_nocache={timestamp}"

    comando = [
        "curl", "-s", "-k",
        "-H", "Cache-Control: no-cache, no-store, must-revalidate",
        "-H", "Pragma: no-cache",
        "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        target_url
    ]

    try:
        resultado = subprocess.run(comando, capture_output=True, text=True, timeout=30)
        html_content = resultado.stdout

        if html_content:
            soup = BeautifulSoup(html_content, 'html.parser')
            div_dolar = soup.find("div", id="dolar")

            if div_dolar:
                strong_tag = div_dolar.find("strong")
                texto_tasa = strong_tag.text.strip() if strong_tag else div_dolar.text.strip()
                texto_limpio = texto_tasa.replace(',', '.')
                match = re.search(r'\d+\.\d+', texto_limpio)

                if match:
                    tasa = float(match.group(0))
                    span_fecha = soup.find("span", class_="date-display-single")
                    fecha = span_fecha.text.strip() if span_fecha else "Fecha no detectada"
                    print(f"✅ Tasa capturada con éxito: {tasa} Bs | Fecha: {fecha}")
                    return tasa, fecha
    except Exception as e:
        print(f"⚠️ Error intentando scraping directo del BCV: {e}")

    # SI FALLA EL SCRAPING DIRECTO, EJECUTA ESTE FALLBACK:
    print("⚠️ BCV bloqueó o no devolvió #dolar. Intentando con API de respaldo...")
    try:
        res = requests.get("https://ve.dolarapi.com/v1/dolares/oficial", timeout=10)
        if res.status_code == 200:
            data = res.json()
            tasa = float(data.get("promedio", 0.0))
            fecha = data.get("fechaActualizacion", "Fecha no detectada")
            if tasa > 0:
                print(f"✅ Tasa capturada desde respaldo: {tasa} Bs | Fecha: {fecha}")
                return tasa, fecha
    except Exception as e:
        print(f"❌ Error al consultar API de respaldo: {e}")

    return None, None
    
def enviar_webhook(url, nombre_bot, payload):
    """Función auxiliar para enviar la notificación a una URL específica"""
    if not url:
        print(f"ℹ️ [{nombre_bot}] No hay URL configurada en los Secrets. Se omite.")
        return

    try:
        print(f"🚀 Enviando datos al {nombre_bot} ({url})...")
        res = requests.post(url, json=payload, timeout=10)

        if res.status_code == 200:
            try:
                datos_respuesta = res.json()
                if datos_respuesta.get("status") == "ignored":
                    print(f"🤔 [{nombre_bot}] La tasa de hoy ya estaba registrada. Sin cambios.")
                else:
                    print(f"🔥 [{nombre_bot}] ¡Tasa enviada y actualizada con éxito!")
            except Exception:
                print(f"⚠️ [{nombre_bot}] Petición exitosa (200 OK) pero no devolvió JSON. Respuesta: {res.text[:100]}")
        else:
            print(f"❌ [{nombre_bot}] El bot rechazó la actualización. Código ({res.status_code}) - Respuesta: {res.text[:100]}")

    except Exception as e:
        print(f"❌ [{nombre_bot}] Error enviando la notificación: {e}")
        

def notificar_al_bot(tasa, fecha):
    if not tasa or not fecha:
        print("⚠️ No hay datos válidos para enviar al bot.")
        return

    json_payload = {
        "clave": CLAVE_SECRETA_BCV,
        "tasa": tasa,
        "fecha": fecha
    }

    # 1. Notificamos al Bot Principal
    enviar_webhook(URL_BOT_RAILWAY, "Bot Principal", json_payload)

    # 2. Notificamos al Bot Secundario
    enviar_webhook(URL_BOT_RAILWAY_SECUNDARIO, "Bot Secundario", json_payload)

def construir_url_predicciones(url_base_o_bcv):
    if not url_base_o_bcv:
        return None
    limpia = url_base_o_bcv.strip().rstrip("/")
    if limpia.endswith("/actualizar_bcv"):
        return limpia[:-len("/actualizar_bcv")] + "/actualizar_predicciones"
    if limpia.endswith("/actualizar_predicciones"):
        return limpia
    return f"{limpia}/actualizar_predicciones"


URL_PREDICCIONES_JSON = os.getenv("URL_PREDICCIONES_JSON")

def obtener_top5_predicciones_fuente():
    url_futbol = (
        "https://gamma-api.polymarket.com/events"
        "?tag_slug=soccer&active=true&closed=false&order=volume24hr&ascending=false&limit=30"
    )
    try:
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Accept-Encoding": "gzip",
        }
        res = requests.get(url_futbol, headers=headers, timeout=12)
        if res.status_code != 200:
            print(f"⚠️ [PREDICCIONES] Polymarket Fútbol respondió HTTP {res.status_code}")
            return []

        eventos = res.json()
        if not isinstance(eventos, list):
            return []

        candidatos = []
        partidos_vistos = set()

        for ev in eventos:
            if not isinstance(ev, dict) or ev.get("closed"):
                continue

            titulo = str(ev.get("title") or "").strip()
            if not titulo:
                continue

            titulo_lower = titulo.lower()
            # Omitir sub-mercados secundarios para priorizar el partido principal
            if "more markets" in titulo_lower or "exact score" in titulo_lower:
                continue

            clave_partido = titulo_lower.split(" - ")[0].strip()
            if clave_partido in partidos_vistos:
                continue

            mercados_ev = ev.get("markets") or []
            if not isinstance(mercados_ev, list) or len(mercados_ev) == 0:
                continue

            opciones_partido = []

            if len(mercados_ev) >= 3:
                for m in mercados_ev[:3]:
                    if not isinstance(m, dict):
                        continue
                    nombre_op = str(
                        m.get("groupItemTitle")
                        or m.get("question")
                        or ""
                    ).strip()
                    prices_raw = m.get("outcomePrices")
                    try:
                        prices = (
                            json.loads(prices_raw)
                            if isinstance(prices_raw, str)
                            else (prices_raw or [])
                        )
                        if nombre_op and len(prices) > 0:
                            pct = round(float(prices[0]) * 100)
                            if 0 <= pct <= 100:
                                etiqueta = "Empate" if "draw" in nombre_op.lower() else nombre_op[:14]
                                opciones_partido.append((etiqueta, f"{pct}%"))
                    except Exception:
                        pass

            if len(opciones_partido) < 2:
                opciones_partido = []
                m0 = mercados_ev[0]
                if isinstance(m0, dict):
                    outcomes_raw = m0.get("outcomes")
                    prices_raw = m0.get("outcomePrices")
                    try:
                        outcomes = (
                            json.loads(outcomes_raw)
                            if isinstance(outcomes_raw, str)
                            else (outcomes_raw or [])
                        )
                        prices = (
                            json.loads(prices_raw)
                            if isinstance(prices_raw, str)
                            else (prices_raw or [])
                        )
                        for idx, op_name in enumerate(outcomes):
                            if idx < len(prices):
                                pct = round(float(prices[idx]) * 100)
                                if 0 <= pct <= 100:
                                    etiqueta = "Empate" if "draw" in str(op_name).lower() else str(op_name)[:14]
                                    opciones_partido.append((etiqueta, f"{pct}%"))
                    except Exception:
                        pass

            if len(opciones_partido) < 2:
                continue

            partidos_vistos.add(clave_partido)

            vol_num = float(ev.get("volume24hr") or ev.get("volume") or 0)
            if vol_num >= 1_000_000:
                vol_str = f"${vol_num / 1_000_000:.2f}M"
            elif vol_num >= 1_000:
                vol_str = f"${vol_num / 1_000:.2f}K"
            else:
                vol_str = f"${vol_num:.0f}"

            es_en_vivo = bool(ev.get("live"))
            estado = "En vivo" if es_en_vivo else "Programado"

            liga = "Fútbol"
            tags = ev.get("tags") or []
            if isinstance(tags, list):
                for t in tags:
                    if isinstance(t, dict):
                        lbl = str(t.get("label") or "").strip()
                        if lbl and lbl.lower() not in ("sports", "soccer", "games"):
                            liga = f"Fútbol · {lbl}"
                            break

            candidatos.append((
                1 if es_en_vivo else 0,
                vol_num,
                {
                    "evento": titulo[:75],
                    "categoria": liga,
                    "volumen": vol_str,
                    "opciones": opciones_partido[:3],
                    "estado": estado,
                },
            ))

        candidatos.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [item[2] for item in candidatos[:5]]

    except Exception as e:
        print(f"⚠️ [PREDICCIONES] Error consultando fútbol en Polymarket: {e}")
        return []



def notificar_predicciones_al_bot(top5):
    if not isinstance(top5, list) or len(top5) == 0:
        print("ℹ️ [PREDICCIONES] Sin datos nuevos para enviar; se conserva lo actual en Redis.")
        return

    payload_predicciones = {
        "clave": CLAVE_SECRETA_BCV,
        "top5": top5[:5],
    }

    url_sec_pred = construir_url_predicciones(URL_BOT_RAILWAY_SECUNDARIO)
    if url_sec_pred:
        enviar_webhook(url_sec_pred, "Bot Secundario (Predicciones)", payload_predicciones)

if __name__ == "__main__":
    tasa, fecha = obtener_tasa_bcv_bypass()
    if tasa and fecha:
        notificar_al_bot(tasa, fecha)

    top5_pred = obtener_top5_predicciones_fuente()
    notificar_predicciones_al_bot(top5_pred)

        
