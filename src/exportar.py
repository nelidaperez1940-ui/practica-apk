"""Exportar toda la base a un JSON y volver a cargarla, para que una IA la pueda leer y cambiar.

Pensado para lo que venga: hoy sirve para que una IA le ponga rubro (color) a los productos;
mañana, para lo que se necesite. Por eso es genérico: vuelca las tablas tal cual están, y al
volver a cargarlas no sabe nada de rubros ni de nada en particular.

Lo que vuelve de la IA NO toca la base directamente. Se arma una copia de los datos con los
cambios, se revisa que sea coherente (tipos, reglas de cada tabla, referencias entre tablas),
se le cuenta a la persona qué cambia, y recién si dice que sí se reemplaza todo con la misma
vía de las copias de seguridad: con copia previa y botón de deshacer.
"""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from datetime import date

import datos as d

FORMATO = "negocia-base"
LIMITE = 30_000_000  # caracteres

# lo mínimo para clasificar: liviano para pegarle a una IA
ALCANCES = {"todo": None, "productos": ("rubro", "producto", "presentacion")}

NOMBRES = {
    "rubro": "rubros", "producto": "productos", "presentacion": "presentaciones",
    "proveedor": "proveedores", "precio": "precios", "importacion": "recibos",
    "linea": "renglones de recibos", "equivalencia": "equivalencias",
    "alias_proveedor": "nombres de proveedores", "ajuste": "ajustes",
}
COLUMNAS = {"categoria": "rubro", "centavos": "precio", "presentacion_id": "presentación",
            "proveedor_id": "proveedor", "producto_id": "producto", "activo": "visible",
            # de la tabla de rubros, en palabras de la pantalla y no de la base
            "color_defecto": "color de fábrica", "color_texto": "letra", "tono_a": "tonos de las filas",
            "tono_b": "tonos de las filas", "texto_lista": "letra de las filas", "incluye": "qué incluye",
            "no_va": "qué no va", "criterio": "criterio", "para_ia": "frase para la IA",
            "clave": "clave de VERITAS"}
# si cambia alguna de estas en un precio ya cargado, hay plata de por medio
COLUMNAS_DE_PLATA = {"centavos", "fecha", "presentacion_id", "proveedor_id", "tipo", "anulado_en"}
TECNICAS = {"creado_en", "modificado_en", "version", "busqueda"}

INSTRUCCIONES = [
    "Esta es la base de datos de NegocIA, una app que anota a qué precio compra productos un comercio.",
    "Hacé solo lo que te pida la persona y devolvé el JSON completo, en un único bloque de código "
    "y sin explicaciones adentro.",
    "Reglas que no se pueden romper: no cambies «formato» ni «esquema»; no cambies ningún «id»; no "
    "agregues ni quites columnas ni tablas; no cambies precios (centavos), fechas ni proveedores "
    "salvo que la persona lo pida con todas las letras.",
    "No borres filas a menos que te lo pidan: devolvé todas las que recibiste.",
    "Si no estás seguro de un valor, dejalo como estaba.",
    "producto.categoria es la letra de un rubro de la tabla «rubro», o '' si no tiene. Para clasificar "
    "mirá el nombre del producto y las columnas «incluye», «no_va» y «criterio» del rubro.",
    "rubro.color es '#RRGGBB'. «color_texto», «tono_a», «tono_b» y «texto_lista» (también '#RRGGBB') "
    "pueden quedar vacíos '': la app elige sola colores que se lean bien. Si los ponés, tiene que haber "
    "buen contraste entre la letra y el fondo, o la app los ignora.",
    "«precio_por» dice cómo se compara el precio: 'unidad' (se vende entero: una botella de 1,25 L vale "
    "lo que vale la botella) o 'medida' (se vende suelto o al corte: se mira el precio del kilo o del "
    "litro). En «producto» puede ser '' (la app lo deduce); en «rubro» es lo habitual de ese rubro.",
    "Las columnas «busqueda», «creado_en», «modificado_en» y «version» las maneja la app: no hace "
    "falta que las toques.",
    "Los precios están en centavos enteros: $38,50 es 3850. «activo»: 1 es visible, 0 es oculto.",
]
INSTRUCCIONES_PARCIAL = [
    "Esta exportación trae solo las tablas rubro, producto y presentacion. Devolvé esas mismas "
    "tablas: lo que no mandes queda como está en la app, y lo que mandes reemplaza a lo de la app."]


# ---------------------------------------------------------------- exportar

def _tablas(con) -> list[str]:
    nombres = [f[0] for f in con.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY rowid")]
    primeras = [t for t in ("rubro", "producto", "presentacion", "proveedor", "precio") if t in nombres]
    return primeras + [t for t in nombres if t not in primeras]


def crear(base: d.Base, alcance: str = "todo", app: str = "NegocIA") -> str:
    """Todo (o lo que pida el alcance) en un JSON: una fila por renglón, para que se pueda leer."""
    if alcance not in ALCANCES:
        raise ValueError("alcance desconocido")
    with closing(sqlite3.connect(base.ruta)) as con:
        con.row_factory = sqlite3.Row
        con.execute("BEGIN")  # una foto: nada cambia a mitad de la exportación
        version = con.execute("PRAGMA user_version").fetchone()[0]
        pedidas = ALCANCES[alcance]
        bloques = []
        for tabla in _tablas(con):
            if pedidas is not None and tabla not in pedidas:
                continue
            filas = [json.dumps(dict(f), ensure_ascii=False, separators=(",", ":"))
                     for f in con.execute(f'SELECT * FROM "{tabla}" ORDER BY rowid')]
            cuerpo = ",\n".join("      " + f for f in filas)
            bloques.append(f'    {json.dumps(tabla)}: [\n{cuerpo}\n    ]' if filas
                           else f'    {json.dumps(tabla)}: []')
    cabecera = {"formato": FORMATO, "esquema": version, "app": app,
                "exportado": d._ahora(), "alcance": alcance,
                "instrucciones": INSTRUCCIONES + (INSTRUCCIONES_PARCIAL if pedidas else [])}
    inicio = json.dumps(cabecera, ensure_ascii=False, indent=2)
    return inicio[:-2] + ',\n  "tablas": {\n' + ",\n".join(bloques) + "\n  }\n}\n"


# ---------------------------------------------------------------- volver a cargar

def _error(texto: str):
    return d.ErrorDatos(texto)


def _leer_json(texto) -> dict:
    texto = (texto or "").strip()
    if not texto:
        raise _error("No hay nada para leer. Copiá primero la respuesta de la IA.")
    if len(texto) > LIMITE:
        raise _error("Ese texto es demasiado largo.")
    desde, hasta = texto.find("{"), texto.rfind("}")
    if desde < 0:
        raise _error("Ahí no hay un JSON. Usá el botón «copiar» del bloque de código de la IA.")
    if hasta < desde:
        raise _error("El JSON está incompleto: le falta el final. Si la IA lo cortó, pedile que lo "
                     "mande de nuevo, completo.")
    try:
        datos = json.loads(texto[desde:hasta + 1], parse_constant=lambda _: None)
    except (ValueError, RecursionError) as error:
        renglon = getattr(error, "lineno", None)
        donde = f" (renglón {renglon} del texto)" if renglon else ""
        raise _error(f"El JSON está mal armado o incompleto{donde}. "
                     "Pedile a la IA que lo mande de nuevo, completo.") from None
    if not isinstance(datos, dict) or datos.get("formato") != FORMATO:
        raise _error("Ese JSON no es una exportación de NegocIA. ¿Es el que te devolvió la IA?")
    version = datos.get("esquema")
    if isinstance(version, bool) or not isinstance(version, int):
        raise _error("Al JSON le falta «esquema».")
    if version > d.VERSION_ESQUEMA:
        raise _error("Ese JSON es de una versión más nueva de NegocIA.")
    if version < d.VERSION_ESQUEMA:
        raise _error("Ese JSON es de una versión más vieja de NegocIA. Exportá de nuevo y repetí el pedido.")
    if not isinstance(datos.get("tablas"), dict) or not datos["tablas"]:
        raise _error("Al JSON le faltan las «tablas».")
    return datos


def _esquema(con) -> dict:
    esquema = {}
    for (tabla,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
        columnas = [{"nombre": c[1], "tipo": c[2].upper(), "obligatoria": bool(c[3]), "pk": c[5],
                     # el valor de fábrica es una frase de SQL de nuestro propio esquema ('' o 0, etc.)
                     "defecto": None if c[4] is None else con.execute(f"SELECT {c[4]}").fetchone()[0]}
                    for c in con.execute(f'PRAGMA table_info("{tabla}")')]
        claves = [c["nombre"] for c in columnas if c["pk"]]
        if len(claves) != 1:
            raise _error("La base tiene una tabla que esta versión no sabe exportar.")
        esquema[tabla] = {"columnas": columnas, "pk": claves[0]}
    return esquema


def _quien(tabla: str, fila: dict) -> str:
    nombre = fila.get("nombre") or fila.get("descripcion") or fila.get("letra") or fila.get("clave")
    return f"«{nombre}»" if isinstance(nombre, str) and nombre else f"número {fila.get('_n', '?')}"


def _valor(tabla: str, columna: dict, valor, fila: dict):
    donde = f"En «{tabla}», {_quien(tabla, fila)}, columna «{columna['nombre']}»"
    if isinstance(valor, bool):
        valor = int(valor)
    if isinstance(valor, float):
        if not math.isfinite(valor) or not valor.is_integer():
            raise _error(f"{donde}: tiene decimales ({valor}) y tiene que ser un número entero.")
        valor = int(valor)
    if valor is None:
        if columna["obligatoria"]:
            raise _error(f"{donde}: no puede quedar vacía.")
        return None
    if columna["tipo"] == "TEXT":
        if not isinstance(valor, str):
            raise _error(f"{donde}: tiene que ser texto, y vino {valor!r}.")
        return valor
    if columna["tipo"] == "INTEGER":
        if not isinstance(valor, int):
            raise _error(f"{donde}: tiene que ser un número entero, y vino {valor!r}.")
        if not -2 ** 63 <= valor < 2 ** 63:
            raise _error(f"{donde}: el número es demasiado grande.")
        return valor
    raise _error(f"{donde}: tipo de dato desconocido.")


def _buscar(tabla: str, fila: dict) -> str | None:
    if tabla == "producto":
        return d.normalizar(f"{fila['nombre']} {fila['marca']}")
    if tabla == "proveedor":
        return d.normalizar(fila["nombre"])
    return None


def _armar(tabla, info, lista, actuales, ahora) -> list[dict]:
    """Las filas que quedan en esa tabla: lo que vino de la IA, completado con lo que ya había."""
    nombres = [c["nombre"] for c in info["columnas"]]
    clave = info["pk"]
    if not isinstance(lista, list):
        raise _error(f"«{tabla}» tiene que ser una lista de filas.")
    resultado, vistas = [], set()
    for n, dada in enumerate(lista, 1):
        if not isinstance(dada, dict):
            raise _error(f"En «{tabla}», la fila {n} no es un objeto.")
        dada = {**dada, "_n": n}
        sobran = sorted(set(dada) - set(nombres) - {"_n"})
        if sobran:
            raise _error(
                f"En «{tabla}», {_quien(tabla, dada)} tiene la columna «{sobran[0]}», que esta versión "
                "de NegocIA no tiene. No se pueden agregar columnas desde acá: pedile a la IA que "
                "no cambie las columnas.")
        id_ = dada.get(clave)
        if not isinstance(id_, str) or not id_.strip():
            raise _error(f"En «{tabla}», {_quien(tabla, dada)} no tiene «{clave}».")
        if id_ in vistas:
            raise _error(f"En «{tabla}», {_quien(tabla, dada)}: «{clave}» está repetido ({id_}).")
        vistas.add(id_)
        antes = actuales.get(id_)
        base = dict(antes) if antes else {"creado_en": ahora, "modificado_en": ahora, "version": 1}
        fila = {c["nombre"]: base.get(c["nombre"], c["defecto"]) for c in info["columnas"]}
        for columna in info["columnas"]:
            if columna["nombre"] in dada:
                fila[columna["nombre"]] = _valor(tabla, columna, dada[columna["nombre"]], dada)
        for columna in info["columnas"]:  # lo que ni vino ni había: que falle con un mensaje claro
            if fila[columna["nombre"]] is None and columna["obligatoria"] \
                    and columna["nombre"] not in TECNICAS and columna["nombre"] != "busqueda":
                if columna["nombre"] not in dada:
                    raise _error(f"En «{tabla}», {_quien(tabla, dada)} no tiene «{columna['nombre']}».")
        for c in ("nombre", "marca", "categoria"):  # se escriben siempre limpios
            if c in fila and isinstance(fila[c], str):
                fila[c] = d.limpiar(fila[c])
        if "busqueda" in fila:
            fila["busqueda"] = _buscar(tabla, fila)
        if antes and "version" in antes:
            distinto = [c for c in nombres if c not in ("modificado_en", "version")
                        and fila[c] != antes[c]]
            if distinto:  # lo cambió alguien: queda anotado para cuando haya que sincronizar
                fila["modificado_en"], fila["version"] = ahora, antes["version"] + 1
            else:
                fila["modificado_en"], fila["version"] = antes["modificado_en"], antes["version"]
        resultado.append(fila)
    return resultado


def _reglas(con) -> None:
    """Lo que las reglas de cada columna no alcanzan a cuidar."""
    uno = lambda sql, *datos: con.execute(sql, datos).fetchone()
    mal = uno("SELECT nombre, categoria FROM producto WHERE categoria != '' "
              "AND categoria NOT IN (SELECT letra FROM rubro) LIMIT 1")
    if mal:
        raise _error(f"El producto «{mal[0]}» tiene el rubro «{mal[1]}», que no está en la tabla «rubro».")
    mal = uno("SELECT descripcion, rubro FROM linea WHERE rubro != '' "
              "AND rubro NOT IN (SELECT letra FROM rubro) LIMIT 1")
    if mal:
        raise _error(f"Un renglón de recibo («{mal[0]}») tiene el rubro «{mal[1]}», que no está en la "
                     "tabla «rubro».")
    for tabla, que in (("producto", "producto"), ("proveedor", "proveedor")):
        vistos = {}
        for id_, nombre in con.execute(f"SELECT id, nombre FROM {tabla}"):
            if not nombre:
                raise _error(f"Hay un {que} sin nombre.")
            clave = d.normalizar(nombre)
            if clave in vistos:
                raise _error(f"Hay dos {que}s con el mismo nombre: «{nombre}». No se puede.")
            vistos[clave] = id_
    for tabla, columna in (("producto", "activo"), ("presentacion", "activo"), ("proveedor", "activo")):
        mal = uno(f"SELECT 1 FROM {tabla} WHERE {columna} NOT IN (0, 1) LIMIT 1")
        if mal:
            raise _error(f"En «{tabla}», «{columna}» tiene que ser 1 (visible) o 0 (oculto).")
    for tabla, columna in (("precio", "fecha"), ("importacion", "fecha")):
        for (valor,) in con.execute(f"SELECT {columna} FROM {tabla} WHERE {columna} IS NOT NULL"):
            try:
                date.fromisoformat(valor)
            except ValueError:
                raise _error(f"En «{tabla}», la fecha «{valor}» no es válida. Va como 2026-12-31.") from None
    for tabla in ("importacion", "linea"):
        for (valor,) in con.execute(f"SELECT avisos FROM {tabla}"):
            try:
                ok = isinstance(json.loads(valor), list)
            except ValueError:
                ok = False
            if not ok:
                raise _error(f"En «{tabla}», la columna «avisos» tiene que ser una lista en JSON.")


def _coherencia(con) -> None:
    _reglas(con)
    for tabla, _, padre, _ in con.execute("PRAGMA foreign_key_check"):
        raise _error(f"En «{NOMBRES.get(tabla, tabla)}» hay algo que apunta a un registro de "
                     f"«{NOMBRES.get(padre, padre)}» que no existe (se borró o se cambió el «id»).")
    if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise _error("Los datos quedarían dañados.")


def revisar(base: d.Base, texto: str) -> dict:
    """Mira qué cambiaría el JSON, sin tocar nada. Devuelve:
      contenido: la base nueva (para pasarle a base.restaurar si la persona acepta)
      cambios: si hay alguna diferencia
      resumen: qué cambia, una línea por tabla
      peligros: lo que conviene mirar dos veces (se borra algo, cambia plata)
    """
    datos = _leer_json(texto)
    temporal = base.ruta + ".json"
    d._borrar(temporal)
    try:
        with open(temporal, "wb") as archivo:
            archivo.write(base.copia())
        with closing(sqlite3.connect(temporal)) as con:
            con.row_factory = sqlite3.Row
            esquema = _esquema(con)
            desconocidas = sorted(set(datos["tablas"]) - set(esquema))
            if desconocidas:
                raise _error(f"La tabla «{desconocidas[0]}» no existe en NegocIA. No se pueden agregar "
                             "tablas desde acá: pedile a la IA que no cambie la estructura.")
            ahora = d._ahora()
            con.execute("PRAGMA foreign_keys = OFF")  # se revisan todas juntas al final
            con.execute("BEGIN")
            diferencias = {}
            for tabla, lista in datos["tablas"].items():
                info = esquema[tabla]
                actuales = {f[info["pk"]]: dict(f) for f in con.execute(f'SELECT * FROM "{tabla}"')}
                nuevas = _armar(tabla, info, lista, actuales, ahora)
                con.execute(f'DELETE FROM "{tabla}"')
                nombres = [c["nombre"] for c in info["columnas"]]
                for n, fila in enumerate(nuevas, 1):
                    try:
                        con.execute(
                            f'INSERT INTO "{tabla}" ({", ".join(nombres)}) '
                            f'VALUES ({", ".join("?" for _ in nombres)})', [fila[c] for c in nombres])
                    except (sqlite3.IntegrityError, OverflowError) as error:
                        raise _error(f"En «{tabla}», {_quien(tabla, {**fila, '_n': n})} no cumple una "
                                     f"regla de la base ({error}).") from None
                clave = info["pk"]
                despues = {f[clave]: f for f in nuevas}
                quitadas = set(actuales) - set(despues)
                agregadas = set(despues) - set(actuales)
                cambiadas, columnas = 0, set()
                for id_ in set(actuales) & set(despues):
                    dif = {c for c in nombres if c not in ("modificado_en", "version")
                           and despues[id_][c] != actuales[id_][c]}
                    if dif:
                        cambiadas += 1
                        columnas |= dif
                diferencias[tabla] = {"agregadas": len(agregadas), "quitadas": len(quitadas),
                                      "cambiadas": cambiadas, "columnas": columnas}
            _coherencia(con)
            con.commit()
            totales = d.Base._contar(con)
        with open(temporal, "rb") as archivo:
            contenido = archivo.read()
    except sqlite3.DatabaseError as error:
        raise _error(f"No se pudo leer el JSON: {error}") from None
    finally:
        d._borrar(temporal)

    resumen, peligros = [], []
    for tabla, df in diferencias.items():
        partes = []
        if df["cambiadas"]:
            que = ", ".join(sorted({COLUMNAS.get(c, c) for c in df["columnas"] if c != "busqueda"})
                            or ["nombre"])
            partes.append(f"{df['cambiadas']} cambian ({que})")
        if df["agregadas"]:
            partes.append(f"{df['agregadas']} nuevos")
        if df["quitadas"]:
            partes.append(f"{df['quitadas']} se borran")
            peligros.append(f"Se borran {df['quitadas']} de {NOMBRES.get(tabla, tabla)}.")
        if partes:
            resumen.append(f"{NOMBRES.get(tabla, tabla).capitalize()}: " + ", ".join(partes) + ".")
        if tabla == "precio":
            if df["columnas"] & COLUMNAS_DE_PLATA:
                peligros.append(f"Cambian {df['cambiadas']} precios que ya estaban cargados: "
                                "mirá que sea lo que pediste.")
            if df["agregadas"]:
                peligros.append(f"Se agregan {df['agregadas']} precios que no los cargaste vos.")
    hay = any(df["cambiadas"] or df["agregadas"] or df["quitadas"] for df in diferencias.values())
    return {"contenido": contenido, "cambios": hay, "resumen": resumen, "peligros": peligros,
            "tablas": list(diferencias), "totales": totales}
