"""Aprender de lo que elegís: ¿el precio de este producto se compara por unidad entera o por kilo/litro?

Una botella de 1,25 L se vende entera: lo que importa es lo que vale la botella. En cambio el
membrillo, la batata, el jamón o las frutas se miran por kilo. Eso no se puede saber solo con el
rubro, así que la app decide con esta prioridad:

  1. lo que ya elegiste para ese producto (si lo elegiste, no se discute);
  2. lo que aprendió de tus otros productos (este módulo);
  3. lo que propuso la IA al leer el recibo;
  4. lo habitual del rubro.

Cómo aprende (no hay nada oculto, solo se cuentan palabras): cada producto al que le elegiste una
forma aporta las palabras de su nombre y de cómo lo escriben tus proveedores. Una palabra se vuelve
una pista cuando aparece en por lo menos dos productos y en 8 de cada 10 se eligió lo mismo.
«Suelto» o «kg» en dos productos por kilo es una pista; «dulce» no, porque hay dulces sueltos y en pote.
Se propone algo solo si las pistas apuntan claramente para un lado. Si no, se calla y decide la IA o
el rubro. Todo se calcula en el momento con tus productos: nada se guarda aparte, así que si corregís
un producto, la app aprende la corrección sola.
"""

from __future__ import annotations

import re
from collections import defaultdict

import datos as d

# palabras que no dicen nada
SIN_VALOR = frozenset("de la el en con sin por para los las del una uno al y x".split())
MINIMO_EJEMPLOS = 2   # en cuántos productos tiene que aparecer una palabra para tenerla en cuenta
PUREZA = 0.8          # qué parte de esos productos tiene que haber elegido lo mismo


def palabras(texto: str) -> set[str]:
    """Las palabras con significado, sin acentos ni mayúsculas ni números ("900", "x24")."""
    return {p for p in re.findall(r"[a-z]{2,}", d.normalizar(texto or "")) if p not in SIN_VALOR}


def ejemplos(base: d.Base) -> list[tuple[set[str], str]]:
    """[(palabras, elección)] de cada producto al que se le eligió una forma de comparar."""
    productos = base._filas("SELECT id, nombre, precio_por FROM producto WHERE precio_por != ''")
    if not productos:
        return []
    escritas = defaultdict(list)  # cómo lo escriben los proveedores
    for f in base._filas("""SELECT s.producto_id AS id, e.descripcion FROM equivalencia e
                            JOIN presentacion s ON s.id = e.presentacion_id"""):
        escritas[f["id"]].append(f["descripcion"])
    return [(palabras(" ".join([p["nombre"], *escritas[p["id"]]])), p["precio_por"])
            for p in productos]


def predecir(base: d.Base, texto: str, muestras=None) -> tuple[str | None, list[str]]:
    """(«unidad» | «medida» | None, las palabras que lo explican). None = no hay pistas claras."""
    if muestras is None:
        muestras = ejemplos(base)
    cuenta = defaultdict(lambda: {"unidad": 0, "medida": 0})
    for conjunto, eleccion in muestras:
        for palabra in conjunto:
            cuenta[palabra][eleccion] += 1
    votos = {"unidad": 0, "medida": 0}
    motivos = {"unidad": [], "medida": []}
    for palabra in palabras(texto):
        c = cuenta.get(palabra)
        if not c:
            continue
        n = c["unidad"] + c["medida"]
        mejor = "medida" if c["medida"] > c["unidad"] else "unidad"
        if n < MINIMO_EJEMPLOS or c[mejor] / n < PUREZA:
            continue
        votos[mejor] += n
        motivos[mejor].append((n, palabra))
    ganador, otro = sorted(votos, key=votos.get, reverse=True)
    if votos[ganador] < MINIMO_EJEMPLOS or votos[ganador] < 2 * votos[otro]:
        return None, []
    return ganador, [palabra for _, palabra in sorted(motivos[ganador], reverse=True)[:3]]


def del_rubro(base: d.Base, letra: str) -> str:
    fila = base._fila("SELECT precio_por FROM rubro WHERE letra = ?", (letra or "",))
    return fila["precio_por"] if fila else "unidad"


def decidir(base: d.Base, texto: str, rubro: str = "", ia: str = "", muestras=None) -> tuple[str, str]:
    """(elección, origen) para algo que todavía no tiene una elegida: «aprendido», «ia» o «rubro»."""
    aprendido, _ = predecir(base, texto, muestras)
    if aprendido:
        return aprendido, "aprendido"
    if ia in d.PRECIO_POR:
        return ia, "ia"
    return del_rubro(base, rubro), "rubro"


def de_un_producto(base: d.Base, producto: dict) -> tuple[str, str]:
    """(elección, origen) de un producto ya cargado: «producto» si se eligió, si no lo que deduce la app."""
    if producto["precio_por"]:
        return producto["precio_por"], "producto"
    return decidir(base, producto["nombre"], producto["categoria"])


NOMBRES = {"unidad": "por unidad entera", "medida": "por kilo o litro"}


def explicar(base: d.Base, origen: str, texto: str = "", rubro: str = "") -> str:
    """La frase que le cuenta a la persona de dónde salió la elección."""
    if origen == "vos":
        return "Lo elegiste vos"
    if origen == "producto":
        return "Lo elegiste antes para este producto"
    if origen == "ia":
        return "Lo propuso la IA"
    if origen == "aprendido":
        _, pistas = predecir(base, texto)
        if pistas:
            return "Lo aprendió de tus productos: " + ", ".join(f"«{p}»" for p in pistas)
        return "Lo aprendió de tus productos"
    nombre = base._fila("SELECT nombre FROM rubro WHERE letra = ?", (rubro or "",))
    return f"Lo habitual de {nombre['nombre']}" if nombre else "Lo habitual cuando no hay otra pista"
