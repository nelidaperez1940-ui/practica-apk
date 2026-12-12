"""Los rubros de NegocIA: las mismas teclas que usa la calculadora de VERITAS.

Los textos de "incluye", "no va acá" y "criterio" son los tuyos, tal cual. Los colores son
de NegocIA. Esto es lo que trae la app al instalarse: después los rubros viven en la base de
datos (tabla "rubro"), así que se pueden cambiar exportando el JSON y restaurándolo.

Siempre se muestra también la letra: el color solo no alcanza. Y la letra de los textos
siempre contrasta con el fondo (ver "estilo").
"""

from __future__ import annotations

import re

# letra, nombre, color, qué incluye, no va acá, criterio, texto para la IA (vacío: usa los anteriores)
PREDETERMINADOS = (
    ("F", "Fiambres y lácteos", "#EF5350",
     "Quesos, jamón, salame, mortadela, leche, yogur, manteca, crema",
     "Panificados o bebidas sin lácteos",
     "Fiambres y lácteos comparten la tecla F.", ""),
    ("B", "Bebidas", "#42A5F5",
     "Gaseosas, aguas, jugos, cervezas, vinos, sodas, energizantes",
     "Leche o yogur bebible (van en F)",
     "Incluye bebidas con y sin alcohol.", ""),
    ("P", "Panificados", "#FFA726",
     "Pan, semoladas, grisines, bizcochitos de panadería, facturas, prepizzas",
     "Galletitas industriales en paquete",
     "Galletitas dulces van en Golosinas (G) y saladas/crackers en Almacén (A).", ""),
    ("V", "Verduras", "#66BB6A",
     "Verduras, frutas, papas, cebollas, tomates, huevos (si se agrupan acá)",
     "Enlatados o conservas (van en A)",
     "Definí acá si huevos y condimentos frescos entran en V o en A.",
     # mientras eso no esté decidido, la IA no tiene que adivinarlo
     "Incluye: verduras, frutas, papas, cebollas, tomates. No va: enlatados o conservas (van en A). "
     "Huevos y condimentos frescos: dejá el rubro en null."),
    ("H", "Higiene personal", "#AB47BC",
     "Jabón de tocador, shampoo, pasta dental, desodorante, papel higiénico, pañales",
     "Lavandina o detergente de cocina (van en L)",
     "Uso personal vs limpieza del hogar (L).", ""),
    ("T", "Tabaco y cigarrillos", "#90A4AE",
     "Cigarrillos, tabaco armado, filtros, papelillos, encendedores",
     "Caramelos o chicles (van en G)",
     "Todo lo vinculado a cigarrillos y encendido.", ""),
    ("A", "Almacén", "#FDD835",
     "Harina, arroz, fideos, aceite, yerba, azúcar, café, enlatados, galletitas de agua",
     "Golosinas, alfajores y galletitas dulces",
     "Alimentos básicos de despensa y galletitas saladas/crackers.", ""),
    ("M", "Medicamentos", "#F8BBD0",
     "Analgésicos, antiácidos, curitas, gasas, alcohol, productos de botiquín",
     "Cosmética o higiene diaria (van en H)",
     "Tecla M exclusiva para medicamentos y botiquín.", ""),
    ("L", "Limpieza", "#26C6DA",
     "Lavandina, detergente, jabón para ropa, esponjas, trapos, bolsas de residuo",
     "Jabón corporal o shampoo (van en H)",
     "Artículos de limpieza del hogar.", ""),
    ("G", "Golosinas", "#A1887F",
     "Caramelos, chupetines, alfajores, chocolates, chicles, galletitas, snacks dulces",
     "",
     "Resuelve ambigüedad: galletitas, caramelos y alfajores se agrupan en G.", ""),
)


FECHA_INICIAL = "2026-12-09T00:00:00.000000+00:00"
# cómo llama VERITAS a cada rubro (la "clave" de su JSON)
CLAVES = {"F": "fiambres", "B": "bebidas", "P": "panificados", "V": "verduras", "H": "higiene",
          "T": "tabaco", "A": "almacen", "M": "medicamentos", "L": "limpieza", "G": "golosinas"}
COLUMNAS = ("letra", "nombre", "color", "incluye", "no_va", "criterio", "para_ia")

RUBROS = {  # los que trae la app; los que valen son los de la base
    letra: dict(zip(COLUMNAS, (letra, *resto)))
    for letra, *resto in PREDETERMINADOS
}
LETRAS = tuple(RUBROS)


def _sql(texto: str) -> str:
    return "'" + texto.replace("'", "''") + "'"


def sql_inicial() -> tuple[str, ...]:
    """Las sentencias que cargan los rubros la primera vez."""
    return tuple(
        "INSERT INTO rubro (letra, nombre, color, incluye, no_va, criterio, para_ia, clave, orden, "
        "creado_en, modificado_en, version) VALUES ("
        + ", ".join(_sql(x) for x in datos) + f", {_sql(CLAVES.get(datos[0], ''))}, {orden}, "
        f"{_sql(FECHA_INICIAL)}, {_sql(FECHA_INICIAL)}, 1)"
        for orden, datos in enumerate(PREDETERMINADOS))


# Cómo se compara el precio cuando no hay otra pista: lo que se vende al corte o por peso (fiambres,
# verduras y frutas) se mira por kilo; todo lo demás, por unidad entera. Es solo un punto de partida:
# cada producto puede ser distinto, y la app aprende de lo que se elige.
PRECIO_POR_DEFECTO = {"F": "medida", "V": "medida"}


def sql_precio_por() -> tuple[str, ...]:
    """Pone «por kilo o litro» a los rubros que lo traen de fábrica (el resto queda por unidad)."""
    return tuple(f"UPDATE rubro SET precio_por = 'medida' WHERE letra = {_sql(letra)}"
                 for letra, valor in PRECIO_POR_DEFECTO.items() if valor == "medida")


# ---------------------------------------------------------------- colores

NEGRO, BLANCO, GRIS = "#000000", "#FFFFFF", "#9E9E9E"
_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
# cuánto se aclara (o se oscurece) el color en cada una de las dos tonalidades de las listas
MEZCLA_A, MEZCLA_B = 0.15, 0.32
MINIMO = 4.5  # contraste mínimo entre la letra y su fondo


def color_valido(valor) -> bool:
    return isinstance(valor, str) and _COLOR.fullmatch(valor) is not None


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def luminancia(color: str) -> float:
    def canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (canal(v) for v in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(uno: str, otro: str) -> float:
    """Relación de contraste de WCAG: 1 es nada, 21 es negro sobre blanco."""
    a, b = sorted((luminancia(uno), luminancia(otro)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def mezclar(color: str, otro: str, parte: float) -> str:
    return "#" + "".join(f"{round(x + (y - x) * parte):02X}"
                         for x, y in zip(_rgb(color), _rgb(otro)))


def _mejor_letra(*fondos) -> str:
    """Negro o blanco: el que peor se lea, que se lea lo mejor posible, sobre todos esos fondos."""
    return max((NEGRO, BLANCO), key=lambda t: min(contraste(f, t) for f in fondos))


def evaluar(color, texto="", tono_a="", tono_b="", texto_lista="") -> tuple[dict, list[str]]:
    """Todo lo que hace falta para pintar con un rubro, y los avisos si algún color que se
    pidió no se podía usar. Devuelve (estilo, avisos); el estilo tiene:
      base, texto: el color del rubro (botones, insignias) y la letra que se lee sobre él
      a, b, texto_fila: dos tonalidades parecidas para alternar renglones, y su letra.

    Si vienen colores explícitos (por ejemplo los de VERITAS) se usan, siempre que la letra se
    lea bien (contraste de 4,5 o más). Si no, se calculan: la letra es negra o blanca, la que más
    contraste da (el peor caso, un gris medio, igual da 4,5), y las dos tonalidades se corren hacia
    el lado que aumenta ese contraste, así que nunca bajan de lo que da el color mismo.
    """
    avisos = []
    if not color_valido(color):
        color = GRIS
    base = color.upper()
    letra = _mejor_letra(base)
    if color_valido(texto):
        if contraste(base, texto) >= MINIMO:
            letra = texto.upper()
        else:
            avisos.append(f"la letra {texto} no se lee bien sobre {color}")
    hacia = BLANCO if _mejor_letra(base) == NEGRO else NEGRO
    a, b = mezclar(base, hacia, MEZCLA_A), mezclar(base, hacia, MEZCLA_B)
    letra_fila = _mejor_letra(base)
    if color_valido(tono_a) and color_valido(tono_b):
        a2, b2 = tono_a.upper(), tono_b.upper()
        propuesta = texto_lista.upper() if color_valido(texto_lista) else _mejor_letra(a2, b2)
        if min(contraste(a2, propuesta), contraste(b2, propuesta)) >= MINIMO:
            a, b, letra_fila = a2, b2, propuesta
        else:
            avisos.append(f"los tonos {tono_a} y {tono_b} no se leen bien con la letra {propuesta}")
    return {"base": base, "texto": letra, "a": a, "b": b, "texto_fila": letra_fila}, avisos


def estilo(color, texto="", tono_a="", tono_b="", texto_lista="") -> dict:
    return evaluar(color, texto, tono_a, tono_b, texto_lista)[0]


# ---------------------------------------------------------------- textos

def texto_para_ia(rubros=None) -> str:
    """Las reglas de clasificación, para pegar en el pedido a la IA."""
    lineas = []
    for r in (rubros if rubros is not None else RUBROS.values()):
        if r["para_ia"]:
            detalle = r["para_ia"]
        else:
            detalle = f"Incluye: {r['incluye']}."
            if r["no_va"]:
                detalle += f" No va: {r['no_va']}."
            detalle += f" {r['criterio']}"
        lineas.append(f"   {r['letra']} = {r['nombre']}. {detalle}")
    return "\n".join(lineas)


def letra_de(valor) -> str:
    """'F', 'f', 'F - Fiambres'... -> 'F'. Cualquier otra cosa -> ''.
    Si la letra existe de verdad lo decide quien la usa (la lista de rubros está en la base)."""
    if not isinstance(valor, str):
        return ""
    m = re.match(r"\s*([A-Za-z])(?![A-Za-z0-9])", valor)
    return m.group(1).upper() if m else ""
