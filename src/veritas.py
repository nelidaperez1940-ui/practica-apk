"""Traer los rubros y colores que exporta VERITAS (esquema "veritas_rubros_v1").

El JSON de VERITAS no se aplica directamente: se convierte en un cambio a la tabla "rubro" y se
revisa con las mismas reglas que cualquier JSON (exportar.revisar): se arma una copia de los datos,
se verifica que sea coherente, se le cuenta a la persona qué cambia y recién si dice que sí se
reemplaza todo, con copia previa y botón de deshacer.

Cómo se trata:
  - Se busca cada rubro por su letra. Los que ya están se actualizan; los que no, se agregan.
  - Los rubros que VERITAS no manda se conservan: borrarlos dejaría productos sin rubro.
  - Los productos no se tocan nunca.
  - Si VERITAS manda una letra, unos tonos o un color de letra que no se leen bien (contraste menor
    a 4,5), NegocIA no los usa y pone unos automáticos; queda anotado en los avisos.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

import datos as d
import exportar
import rubros

ESQUEMA = "veritas_rubros_v1"
MAXIMO_RUBROS = 26
LIMITE_RESPUESTA = 1_000_000
CAMINO = "/api/rubros"


def _error(texto: str):
    return d.ErrorDatos(texto)


def _extraer(texto) -> dict:
    texto = (texto or "").strip()
    if not texto:
        raise _error("No hay nada para leer. Copiá primero el JSON de VERITAS.")
    if len(texto) > LIMITE_RESPUESTA:
        raise _error("Ese texto es demasiado largo para ser el JSON de rubros.")
    desde, hasta = texto.find("{"), texto.rfind("}")
    if desde < 0:
        raise _error("Ahí no hay un JSON. En VERITAS usá el botón «JSON para NegocIA».")
    if hasta < desde:
        raise _error("El JSON está incompleto: le falta el final. Copialo de nuevo, entero.")
    try:
        datos = json.loads(texto[desde:hasta + 1], parse_constant=lambda _: None)
    except (ValueError, RecursionError):
        raise _error("El JSON está mal armado o incompleto. Copialo de nuevo desde VERITAS.") from None
    if not isinstance(datos, dict):
        raise _error("Ese JSON no es el de rubros de VERITAS.")
    esquema = datos.get("esquema")
    if esquema != ESQUEMA:
        if isinstance(esquema, str) and esquema.startswith("veritas_rubros_"):
            raise _error(f"Ese JSON es de otra versión de VERITAS («{esquema}») y esta versión de "
                         f"NegocIA entiende «{ESQUEMA}».")
        raise _error(f"Ese JSON no es el de rubros de VERITAS: tendría que decir «esquema»: «{ESQUEMA}».")
    return datos


def _texto(valor, donde: str, largo: int, obligatorio=False) -> str:
    if valor is None:
        valor = ""
    if not isinstance(valor, str):
        raise _error(f"{donde} tiene que ser texto.")
    valor = d.limpiar(valor)
    if obligatorio and not valor:
        raise _error(f"{donde} está vacío.")
    if len(valor) > largo:
        raise _error(f"{donde} es demasiado largo (más de {largo} letras).")
    return valor


def _color(valor, donde: str) -> str:
    if valor is None or valor == "":
        return ""
    if not rubros.color_valido(valor):
        raise _error(f"{donde} tiene que ser un color como #RRGGBB, y vino {valor!r}.")
    return valor


def _leer_rubros(datos: dict) -> list[dict]:
    lista = datos.get("rubros")
    if not isinstance(lista, list) or not lista:
        raise _error("Al JSON le falta la lista de «rubros».")
    if len(lista) > MAXIMO_RUBROS:
        raise _error(f"Son demasiados rubros ({len(lista)}): NegocIA usa una letra por rubro, "
                     f"como máximo {MAXIMO_RUBROS}.")
    resultado, letras = [], set()
    for n, r in enumerate(lista, 1):
        if not isinstance(r, dict):
            raise _error(f"El rubro número {n} no es un objeto.")
        letra = r.get("letra")
        if not isinstance(letra, str) or not re.fullmatch(r"\s*[A-Za-z]\s*", letra):
            raise _error(f"El rubro número {n} tiene una «letra» que no es una sola letra "
                         f"de la A a la Z ({letra!r}).")
        letra = letra.strip().upper()
        quien = f"El rubro {letra}"
        if letra in letras:
            raise _error(f"La letra {letra} está repetida.")
        letras.add(letra)
        tonos = r.get("tonalidades_lista")
        if tonos in (None, "", []):
            tonos = ["", ""]
        if not isinstance(tonos, list) or len(tonos) != 2:
            raise _error(f"{quien}: «tonalidades_lista» tiene que tener exactamente dos colores.")
        color = _color(r.get("color"), f"{quien}: «color»")
        if not color:
            raise _error(f"{quien} no tiene «color».")
        resultado.append({
            "letra": letra,
            "nombre": _texto(r.get("nombre"), f"{quien}: «nombre»", 80, obligatorio=True),
            "color": color,
            "clave": _texto(r.get("clave"), f"{quien}: «clave»", 60),
            "color_defecto": _color(r.get("color_defecto"), f"{quien}: «color_defecto»"),
            "color_texto": _color(r.get("color_texto"), f"{quien}: «color_texto»"),
            "tono_a": _color(tonos[0], f"{quien}: «tonalidades_lista»"),
            "tono_b": _color(tonos[1], f"{quien}: «tonalidades_lista»"),
            "texto_lista": _color(r.get("tonalidades_texto"), f"{quien}: «tonalidades_texto»"),
            "incluye": _texto(r.get("incluye"), f"{quien}: «incluye»", 600),
            "no_va": _texto(r.get("excluye"), f"{quien}: «excluye»", 600),
            "criterio": _texto(r.get("dudas_resueltas"), f"{quien}: «dudas_resueltas»", 600),
        })
    return resultado


def a_exportacion(base: d.Base, texto: str) -> tuple[str, list[str]]:
    """Convierte el JSON de VERITAS en un JSON de NegocIA con solo la tabla «rubro»."""
    nuevos = _leer_rubros(_extraer(texto))
    actuales = {r["letra"]: r for r in base.rubros()}
    avisos, filas = [], []
    for orden, r in enumerate(nuevos):
        _, problemas = rubros.evaluar(r["color"], r["color_texto"], r["tono_a"], r["tono_b"],
                                      r["texto_lista"])
        avisos += [f"{r['letra']}: {p}. Se usan colores automáticos." for p in problemas]
        fila = {**r, "orden": orden}
        antes = actuales.get(r["letra"])
        if antes and antes["para_ia"] and any(antes[c] != r[c] for c in ("incluye", "no_va", "criterio")):
            fila["para_ia"] = ""  # esa frase era a medida del texto anterior
        filas.append(fila)
    traidas = {r["letra"] for r in nuevos}
    for letra, r in actuales.items():  # los que VERITAS no manda se quedan, al final
        if letra not in traidas:
            filas.append({"letra": letra, "orden": 1000 + r["orden"]})
    exportacion = {"formato": exportar.FORMATO, "esquema": d.VERSION_ESQUEMA,
                   "tablas": {"rubro": filas}}
    return json.dumps(exportacion, ensure_ascii=False), avisos


def revisar(base: d.Base, texto: str) -> dict:
    """Qué cambiaría en NegocIA con ese JSON de VERITAS (mismo resultado que exportar.revisar,
    más «avisos»: colores de VERITAS que no se pudieron usar)."""
    contenido, avisos = a_exportacion(base, texto)
    plan = exportar.revisar(base, contenido)
    plan["avisos"] = avisos
    return plan


def direccion(texto: str) -> str:
    """Lo que escribió la persona -> la dirección completa. Alcanza con «192.168.1.20:5002»."""
    texto = (texto or "").strip()
    if not texto:
        raise _error("Escribí la dirección de VERITAS, por ejemplo 192.168.1.20:5002.")
    if not re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", texto):
        texto = "http://" + texto
    try:
        partes = urllib.parse.urlsplit(texto)
        puerto = partes.port                      # falla si el puerto no es un número
    except ValueError:
        raise _error("La dirección no está bien escrita. Ejemplo: 192.168.1.20:5002") from None
    if partes.scheme not in ("http", "https") or not partes.hostname:
        raise _error("La dirección tiene que empezar con http:// o https://")
    if puerto == 0:
        raise _error("La dirección no está bien escrita. Ejemplo: 192.168.1.20:5002")
    if partes.path in ("", "/"):
        partes = partes._replace(path=CAMINO)
    return urllib.parse.urlunsplit(partes)


def traer(texto: str, espera: float = 6) -> str:
    """Pide el JSON de rubros a VERITAS por la red local. Es una función común y corriente
    (bloquea hasta que responde): quien la llama desde una pantalla la corre en un hilo."""
    url = direccion(texto)
    pedido = urllib.request.Request(url, headers={"Accept": "application/json",
                                                  "User-Agent": "NegocIA"})
    try:
        with urllib.request.urlopen(pedido, timeout=espera) as respuesta:
            cuerpo = respuesta.read(LIMITE_RESPUESTA + 1)
    except urllib.error.HTTPError as error:
        raise _error(f"VERITAS respondió con un error ({error.code}). Revisá la dirección.") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise _error("No pude conectarme con VERITAS. Fijate que la PC esté prendida, que el "
                     "celular esté en el mismo Wi-Fi y que la dirección esté bien. "
                     "Si no, pegá el JSON a mano.") from None
    if len(cuerpo) > LIMITE_RESPUESTA:
        raise _error("VERITAS mandó demasiado texto para ser el JSON de rubros.")
    try:
        return cuerpo.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _error("VERITAS respondió algo que no es texto.") from None
