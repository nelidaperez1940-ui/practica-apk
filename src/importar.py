"""Lee el JSON que arma la IA a partir de un comprobante.

Regla: ante la duda no se inventa nada. Lo que no se entiende queda vacío y con un aviso,
para que lo resuelva la persona.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import datos as d
import rubros

VERSION_FORMATO = 1
MAXIMO_CENTAVOS = 99_999_999_99
MAXIMO_RENGLONES = 300
PRECIO_RARO = 50_00  # menos de $50 se pide mirar

PEDIDO = """Mirá el comprobante que te adjunto (factura, recibo, remito, presupuesto o lista de precios) y pasalo a JSON para la aplicación NegocIA.

Respondé SOLO con el JSON, dentro de un bloque de código, con esta forma:

{
  "formato": "negocia",
  "version": 1,
  "proveedor": "nombre del que vende, o null",
  "tipo_documento": "factura | recibo | remito | presupuesto | lista | otro",
  "numero": "número del comprobante, o null",
  "fecha": "AAAA-MM-DD, o null",
  "moneda": "ARS",
  "incluye_impuestos": true, false o null,
  "impuestos": número o null,
  "descuento_global": número o null,
  "recargo_global": número o null,
  "total": número o null,
  "renglones": [
    {
      "descripcion": "tal cual está escrita",
      "codigo": "código del proveedor, o null",
      "cantidad": número o null,
      "unidades_por_bulto": número o null,
      "contenido": número o null,
      "unidad_contenido": "g | kg | ml | l, o null",
      "precio_unitario": número o null,
      "descuento": número o null,
      "rubro": "una letra, o null",
      "se_compara_por": "unidad | medida, o null",
      "total": número o null,
      "duda": "qué no pudiste leer bien, o null"
    }
  ],
  "dudas": ["dudas sobre el comprobante en general"]
}

Reglas:
1. Copiá lo que dice el papel. No inventes ni completes nada: si un dato no está o no se lee, poné null y explicalo en "duda".
2. Los números van sin separador de miles y con punto para los decimales. Tres mil ochocientos con cincuenta es 3800.50 (nunca 3.800,50 ni 3.800).
3. Un renglón por cada renglón del comprobante, en el mismo orden. No juntes ni saltees ninguno.
4. "descripcion" va tal cual, con sus abreviaturas.
5. "cantidad" es cuántos se compraron o cotizaron. "precio_unitario" es el precio de UNO de esos.
6. "unidades_por_bulto" es cuántas unidades trae cada uno: un pack de 12 es 12, una unidad suelta es 1. Si no se sabe, null.
7. "contenido" y "unidad_contenido" son el tamaño de cada unidad (900 y "ml"). Si se vende suelto por kilo o por litro: contenido 1, unidad "kg" o "l", y en "cantidad" los kilos o litros.
8. No cambies ningún número para que las cuentas cierren. Si no cierran, decilo en "dudas".
9. "rubro" es UNA letra de esta lista. Si no encaja con claridad o dudás entre dos, poné null:
@@RUBROS@@
10. Los rubros son una ayuda para ordenar: no cambian ningún precio ni cantidad.
11. "se_compara_por" dice cómo tiene sentido mirar el precio de ese producto. "unidad": se vende entero, y vale lo que vale cada uno (una botella aunque sea de 1,25 L, un paquete, una lata, una caja, un frasco). "medida": se vende suelto o al corte y el precio que importa es el del kilo o el litro (fiambres y quesos al corte, frutas y verduras, dulce suelto, membrillo, batata). Si dudás, null. No cambia ningún precio ni cantidad."""
_PEDIDO_BASE = PEDIDO


def pedido(lista_de_rubros=None) -> str:
    """El pedido para la IA, con los rubros que hay ahora en la base (o los de fábrica)."""
    return _PEDIDO_BASE.replace("@@RUBROS@@", rubros.texto_para_ia(lista_de_rubros))


PEDIDO = pedido()

_UNIDADES = {
    "g": "g", "gr": "g", "grs": "g", "gramos": "g",
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg",
    "ml": "ml", "cc": "ml", "cm3": "ml",
    "l": "l", "lt": "l", "lts": "l", "litro": "l", "litros": "l",
}
_COMPRA = {"factura", "recibo", "ticket", "remito", "boleta", "compra"}
_OFERTA = {"presupuesto", "lista", "lista de precios", "oferta", "cotizacion"}


_POR_UNIDAD = {"unidad", "unidades", "por unidad", "entero", "por unidad entera"}
_POR_MEDIDA = {"medida", "peso", "volumen", "kilo", "litro", "kg", "por kilo", "por litro",
               "peso o volumen", "peso_o_volumen", "por kilo o litro", "kilo o litro"}


def _precio_por(valor) -> str:
    """Lo que dijo la IA de cómo se compara el precio, o '' si no dijo nada claro."""
    if not isinstance(valor, str):
        return ""
    clave = d.normalizar(valor).replace("_", " ")
    if clave in _POR_UNIDAD:
        return "unidad"
    if clave in {x.replace("_", " ") for x in _POR_MEDIDA}:
        return "medida"
    return ""


def extraer(texto: str) -> dict:
    """Saca el objeto JSON de la respuesta de la IA, aunque venga rodeado de charla."""
    texto = (texto or "").strip()
    if not texto:
        raise d.ErrorDatos("No hay nada para leer. Copiá primero la respuesta de la IA.")
    if len(texto) > 500_000:
        raise d.ErrorDatos("Ese texto es demasiado largo para ser un recibo.")
    desde, hasta = texto.find("{"), texto.rfind("}")
    if desde < 0 or hasta < desde:
        raise d.ErrorDatos("Ahí no hay un JSON. Usá el botón «copiar» del bloque de código de la IA.")
    try:
        datos = json.loads(texto[desde:hasta + 1], parse_float=Decimal, parse_constant=lambda _: None)
    except (ValueError, RecursionError) as error:
        renglon = getattr(error, "lineno", None)
        donde = f" (renglón {renglon} del texto)" if renglon else ""
        raise d.ErrorDatos(f"El JSON está mal armado o incompleto{donde}. "
                           "Pedile a la IA que lo mande de nuevo.") from None
    if not isinstance(datos, dict) or not isinstance(datos.get("renglones"), list):
        raise d.ErrorDatos("El JSON no tiene la lista de renglones. ¿Usaste el pedido de NegocIA?")
    return datos


def _texto(valor, largo: int = 200) -> str:
    if valor is None or isinstance(valor, (dict, list, bool)):
        return ""
    texto = d.limpiar(str(valor))[:largo]
    return "" if texto.lower() in ("null", "none") else texto


def _numero(valor):
    """Un número del JSON, o un texto sin ninguna ambigüedad. Si no, None."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        numero = Decimal(valor) if abs(valor) < 10 ** 12 else None
    elif isinstance(valor, Decimal):
        numero = valor
    elif isinstance(valor, str) and re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,2})?", valor.strip()):
        numero = Decimal(valor.strip())
    else:
        return None
    # exponentes enormes (1e999999999) dejarían la app calculando para siempre
    if numero is None or not numero.is_finite() or (numero and abs(numero.adjusted()) > 12):
        return None
    return numero


def _plata(valor, nombre: str, avisos: list):
    """Centavos, o None. Un '3.800' no se adivina: puede ser 3,80 o 3800."""
    if valor is None:
        return None
    numero = _numero(valor)
    if numero is None:
        avisos.append(f"No entiendo {nombre}: «{_texto(valor, 30)}».")
        return None
    if re.fullmatch(r"[1-9][0-9]{0,2}\.[0-9]{3}", str(valor)):
        avisos.append(f"{nombre.capitalize()} vino como {valor}: ¿son miles? Escribilo a mano.")
        return None
    if not 0 < numero <= Decimal(MAXIMO_CENTAVOS) / 100:
        if numero != 0:
            avisos.append(f"{nombre.capitalize()} no es válido: {numero}.")
        return None
    return int((numero * 100).to_integral_value(ROUND_HALF_UP)) or None


def _acotar(centavos):
    """Un precio calculado solo vale si es razonable."""
    return centavos if centavos and 0 < centavos <= MAXIMO_CENTAVOS else None


def _duda(valor) -> str:
    """Cualquier marca de duda cuenta, venga como texto, lista o simple «true»."""
    if valor is None or valor is False or valor in ("", [], {}):
        return ""
    if isinstance(valor, list):
        partes = [_texto(x) for x in valor if _texto(x)]
        return "; ".join(partes) or "marcó una duda"
    texto = _texto(valor)
    if isinstance(valor, str) and (not texto or texto.lower() in ("no", "ninguna")):
        return ""
    return texto or "marcó una duda"


def _hay(valor) -> bool:
    """¿Vino un descuento o recargo distinto de cero?"""
    return valor not in (None, "", 0, "0", "null") and valor != Decimal(0)


def _fecha(valor, avisos: list):
    texto = _texto(valor, 30)
    if not texto:
        avisos.append("El comprobante no tiene fecha: elegila.")
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto):
            raise ValueError
        dia = date.fromisoformat(texto)
    except ValueError:
        avisos.append(f"No entiendo la fecha «{texto}»: elegila.")
        return None
    if dia > date.today() or dia.year < 2000:
        avisos.append(f"La fecha {dia:%d/%m/%Y} no puede ser: elegila.")
        return None
    return dia.isoformat()


def _tolerancia(total: int, renglones: int = 1) -> int:
    return max(100 * renglones, total * 5 // 1000)


def _renglon(r: dict) -> dict:
    avisos: list[str] = []
    descripcion = _texto(r.get("descripcion"))
    if not descripcion:
        avisos.append("El renglón no tiene descripción.")

    unidades = _numero(r.get("unidades_por_bulto"))
    if unidades is not None and (unidades != int(unidades) or not 1 <= unidades <= 9999):
        avisos.append(f"Unidades por bulto raras: {unidades}.")
        unidades = None
    unidades = None if unidades is None else int(unidades)

    contenido = unidad = None
    crudo, nombre_unidad = r.get("contenido"), _texto(r.get("unidad_contenido"), 12).lower().rstrip(".")
    if crudo is not None or nombre_unidad:
        numero, unidad = _numero(crudo), _UNIDADES.get(nombre_unidad)
        if numero is not None and unidad:
            en_base = numero * d.UNIDADES[unidad][1]
            if 0 < en_base < 10_000_000 and en_base == int(en_base):
                contenido = int(en_base)
        if contenido is None:
            unidad = None
            avisos.append("No quedó claro el tamaño.")

    cantidad = _numero(r.get("cantidad"))
    if cantidad is not None and not Decimal("0.001") <= cantidad < 1_000_000:
        cantidad = None

    unitario = _plata(r.get("precio_unitario"), "el precio unitario", avisos)
    hubo_duda_unitario = r.get("precio_unitario") is not None and unitario is None
    total = _plata(r.get("total"), "el total del renglón", avisos)
    con_descuento = _hay(r.get("descuento"))

    precio, alternativo = unitario, None
    pagado = None
    if total and cantidad:
        bruto = int((total / cantidad).to_integral_value(ROUND_HALF_UP))
        pagado = _acotar(bruto)
        if bruto and not pagado:
            avisos.append("Con el total y la cantidad sale un precio imposible.")
    if unitario is None:
        if pagado and not hubo_duda_unitario:
            precio = pagado
            avisos.append("No figura el precio unitario: lo calculé con el total y la cantidad.")
        else:
            alternativo = pagado
            avisos.append("Falta el precio.")
    elif pagado and abs(unitario * cantidad - total) > _tolerancia(total):
        if con_descuento and pagado < unitario:
            precio, alternativo = pagado, unitario
            avisos.append(f"Tiene descuento: propongo lo que pagaste por cada uno. "
                          f"Sin descuento era {d.pesos(unitario)}.")
        else:
            alternativo = pagado
            avisos.append(f"Las cuentas no cierran: según el total, cada uno sale {d.pesos(pagado)}.")
    elif con_descuento:
        avisos.append("Dice que tiene descuento: revisá cuánto pagaste.")

    if precio and precio < PRECIO_RARO:
        avisos.append(f"Precio muy bajo ({d.pesos(precio)}): ¿no serán miles?")

    duda = _duda(r.get("duda"))
    if duda:
        avisos.append(f"La IA dudó: {duda}")
    return {
        "descripcion": descripcion or "(sin descripción)", "codigo": _texto(r.get("codigo"), 60),
        "unidades": unidades, "contenido": contenido, "unidad": unidad,
        "cantidad": "" if cantidad is None else format(cantidad.normalize(), "f"),
        "centavos": precio, "alternativo": alternativo, "avisos": avisos,
        "rubro": rubros.letra_de(r.get("rubro")),
        "precio_por": _precio_por(r.get("se_compara_por")),
        "_total": total or (int(unitario * cantidad) if unitario and cantidad else None),
    }


def leer(texto: str) -> dict:
    crudo = extraer(texto)
    if crudo.get("formato") not in (None, "negocia"):
        raise d.ErrorDatos("Ese JSON no es del formato de NegocIA.")
    version = _numero(crudo.get("version"))
    if version is not None and version > VERSION_FORMATO:
        raise d.ErrorDatos("Ese JSON es de una versión más nueva del formato.")
    if not crudo["renglones"]:
        raise d.ErrorDatos("El JSON no tiene ningún renglón.")
    if len(crudo["renglones"]) > MAXIMO_RENGLONES:
        raise d.ErrorDatos(f"Son demasiados renglones (el máximo es {MAXIMO_RENGLONES}).")

    avisos: list[str] = []
    renglones = [_renglon(r) for r in crudo["renglones"] if isinstance(r, dict)]
    if len(renglones) != len(crudo["renglones"]):
        avisos.append("Hubo renglones que no se pudieron leer. Compará con el papel.")
    if not renglones:
        raise d.ErrorDatos("No se pudo leer ningún renglón.")

    fecha = _fecha(crudo.get("fecha"), avisos)
    clase = d.normalizar(_texto(crudo.get("tipo_documento"), 40))
    tipo = "compra" if clase in _COMPRA else "oferta" if clase in _OFERTA else None
    if not tipo:
        avisos.append("No se sabe si es una compra o una oferta: elegilo.")
    moneda = _texto(crudo.get("moneda"), 20)
    if moneda.lower() not in ("", "ars", "$", "peso", "pesos"):
        avisos.append(f"Ojo: la moneda dice «{moneda}», no pesos.")
    incluye = crudo.get("incluye_impuestos")
    impuestos = "si" if incluye is True else "no" if incluye is False else "nose"
    if impuestos == "no":
        avisos.append("Los precios no incluyen impuestos.")
    if _hay(crudo.get("descuento_global")):
        avisos.append("Hay un descuento general que NO está repartido en los precios.")
    if _hay(crudo.get("recargo_global")):
        avisos.append("Hay un recargo general que NO está repartido en los precios.")

    total = _plata(crudo.get("total"), "el total", avisos)
    sumas = [r.pop("_total") for r in renglones]
    if total and all(sumas) and abs(sum(sumas) - total) > _tolerancia(total, len(sumas)):
        avisos.append(f"Los renglones suman {d.pesos(sum(sumas))} y el total dice {d.pesos(total)}. "
                      "Fijate si falta alguno.")
    dudas = crudo.get("dudas")
    for duda in (dudas if isinstance(dudas, list) else [dudas]):
        if _texto(duda):
            avisos.append(f"La IA avisa: {_texto(duda)}")

    proveedor = _texto(crudo.get("proveedor"), 80)
    numero = _texto(crudo.get("numero"), 60)
    resumen = [d.normalizar(proveedor), fecha, numero, total, [
        [d.normalizar(r["descripcion"]), r["codigo"], r["centavos"], r["cantidad"],
         r["unidades"], r["contenido"], r["unidad"]] for r in renglones]]
    return {
        "proveedor": proveedor, "tipo": tipo, "numero": numero, "fecha": fecha,
        "impuestos": impuestos, "total": total, "avisos": avisos, "renglones": renglones,
        "dudoso": bool(avisos),  # con cualquier aviso del recibo, nada se da por listo solo
        "huella": hashlib.sha256(json.dumps(resumen).encode()).hexdigest(),
    }
