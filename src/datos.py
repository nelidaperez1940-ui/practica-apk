"""Datos de NegocIA (SQLite).

Acá no hay nada de pantalla, para poder probarlo solo.
Reglas que no se rompen:
  - La plata se guarda en centavos (números enteros), nunca con decimales.
  - Un precio no se borra: se anula, y queda en el historial.
"""

from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
import uuid
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal

import rubros

VERSION_ESQUEMA = 4

# unidad que se muestra -> (unidad base, cuántas unidades base son)
UNIDADES = {"g": ("g", 1), "kg": ("g", 1000), "ml": ("ml", 1), "l": ("ml", 1000)}
TIPOS = ("compra", "oferta")
DISPONIBILIDAD = ("mucho", "poco", "nada", "sin_dato")

_COMUNES = """
  creado_en TEXT NOT NULL,
  modificado_en TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
"""

ESQUEMA_V1 = (
    f"""CREATE TABLE producto (
  id TEXT PRIMARY KEY,
  nombre TEXT NOT NULL,
  busqueda TEXT NOT NULL,
  marca TEXT NOT NULL DEFAULT '',
  categoria TEXT NOT NULL DEFAULT '',
  codigo_barras TEXT NOT NULL DEFAULT '',
  observaciones TEXT NOT NULL DEFAULT '',
  activo INTEGER NOT NULL DEFAULT 1,
  {_COMUNES}
)""",
    f"""CREATE TABLE presentacion (
  id TEXT PRIMARY KEY,
  producto_id TEXT NOT NULL REFERENCES producto(id),
  unidades INTEGER NOT NULL CHECK (unidades >= 1),
  contenido INTEGER CHECK (contenido IS NULL OR contenido > 0),
  unidad TEXT CHECK (unidad IS NULL OR unidad IN ('g', 'kg', 'ml', 'l')),
  activo INTEGER NOT NULL DEFAULT 1,
  {_COMUNES},
  CHECK ((contenido IS NULL) = (unidad IS NULL))
)""",
    f"""CREATE TABLE proveedor (
  id TEXT PRIMARY KEY,
  nombre TEXT NOT NULL,
  busqueda TEXT NOT NULL,
  contacto TEXT NOT NULL DEFAULT '',
  telefono TEXT NOT NULL DEFAULT '',
  observaciones TEXT NOT NULL DEFAULT '',
  activo INTEGER NOT NULL DEFAULT 1,
  {_COMUNES}
)""",
    f"""CREATE TABLE precio (
  id TEXT PRIMARY KEY,
  presentacion_id TEXT NOT NULL REFERENCES presentacion(id),
  proveedor_id TEXT NOT NULL REFERENCES proveedor(id),
  fecha TEXT NOT NULL,
  centavos INTEGER NOT NULL CHECK (typeof(centavos) = 'integer' AND centavos > 0),
  tipo TEXT NOT NULL CHECK (tipo IN ('compra', 'oferta')),
  impuestos TEXT NOT NULL DEFAULT 'nose' CHECK (impuestos IN ('si', 'no', 'nose')),
  disponibilidad TEXT NOT NULL DEFAULT 'sin_dato'
    CHECK (disponibilidad IN ('mucho', 'poco', 'nada', 'sin_dato')),
  observaciones TEXT NOT NULL DEFAULT '',
  origen TEXT NOT NULL DEFAULT 'manual',
  anulado_en TEXT,
  anulado_motivo TEXT NOT NULL DEFAULT '',
  {_COMUNES}
)""",
    "CREATE TABLE ajuste (clave TEXT PRIMARY KEY, valor TEXT NOT NULL)",
    "CREATE INDEX precio_por_presentacion ON precio (presentacion_id, fecha)",
    "CREATE INDEX presentacion_por_producto ON presentacion (producto_id)",
)


# 0.2: recibos importados y lo que se aprende de ellos
ESQUEMA_V2 = (
    f"""CREATE TABLE importacion (
  id TEXT PRIMARY KEY,
  estado TEXT NOT NULL CHECK (estado IN ('pendiente', 'confirmada', 'rechazada')),
  json_original TEXT NOT NULL,
  huella TEXT NOT NULL,
  proveedor_id TEXT REFERENCES proveedor(id),
  proveedor_texto TEXT NOT NULL DEFAULT '',
  tipo TEXT CHECK (tipo IS NULL OR tipo IN ('compra', 'oferta')),
  fecha TEXT,
  numero TEXT NOT NULL DEFAULT '',
  total INTEGER,
  impuestos TEXT NOT NULL DEFAULT 'nose' CHECK (impuestos IN ('si', 'no', 'nose')),
  dudoso INTEGER NOT NULL DEFAULT 0,
  avisos TEXT NOT NULL DEFAULT '[]',
  {_COMUNES}
)""",
    f"""CREATE TABLE linea (
  id TEXT PRIMARY KEY,
  importacion_id TEXT NOT NULL REFERENCES importacion(id),
  orden INTEGER NOT NULL,
  descripcion TEXT NOT NULL,
  codigo TEXT NOT NULL DEFAULT '',
  unidades INTEGER,
  contenido INTEGER,
  unidad TEXT,
  cantidad TEXT NOT NULL DEFAULT '',
  centavos INTEGER,
  alternativo INTEGER,
  producto_id TEXT REFERENCES producto(id),
  presentacion_id TEXT REFERENCES presentacion(id),
  asignado TEXT NOT NULL DEFAULT '' CHECK (asignado IN ('', 'equivalencia', 'persona')),
  estado TEXT NOT NULL DEFAULT 'pendiente'
    CHECK (estado IN ('pendiente', 'lista', 'descartada', 'guardada')),
  avisos TEXT NOT NULL DEFAULT '[]',
  precio_id TEXT REFERENCES precio(id),
  tocada INTEGER NOT NULL DEFAULT 0,
  {_COMUNES}
)""",
    f"""CREATE TABLE equivalencia (
  id TEXT PRIMARY KEY,
  proveedor_id TEXT NOT NULL REFERENCES proveedor(id),
  clave TEXT NOT NULL,
  codigo TEXT NOT NULL DEFAULT '',
  descripcion TEXT NOT NULL,
  presentacion_id TEXT NOT NULL REFERENCES presentacion(id),
  {_COMUNES},
  UNIQUE (proveedor_id, clave, codigo)
)""",
    "CREATE TABLE alias_proveedor (clave TEXT PRIMARY KEY, "
    "proveedor_id TEXT NOT NULL REFERENCES proveedor(id))",
    "CREATE INDEX linea_por_importacion ON linea (importacion_id, orden)",
)

# 0.2.1 y 0.2.2: rubros (las teclas de VERITAS). El del producto es su columna "categoria" (la letra);
# el de cada renglón es el que propone la IA o elige la persona, y se pasa al producto al guardar.
_HEX6 = "#" + "[0-9A-Fa-f]" * 6

ESQUEMA_V3 = (
    f"""CREATE TABLE rubro (
  letra TEXT PRIMARY KEY CHECK (length(letra) = 1 AND letra GLOB '[A-Z]'),
  nombre TEXT NOT NULL CHECK (nombre != ''),
  color TEXT NOT NULL CHECK (length(color) = 7 AND color GLOB '{_HEX6}'),
  incluye TEXT NOT NULL DEFAULT '',
  no_va TEXT NOT NULL DEFAULT '',
  criterio TEXT NOT NULL DEFAULT '',
  para_ia TEXT NOT NULL DEFAULT '',
  orden INTEGER NOT NULL,
  clave TEXT NOT NULL DEFAULT '',
  color_defecto TEXT NOT NULL DEFAULT '' CHECK (color_defecto = '' OR color_defecto GLOB '{_HEX6}'),
  color_texto TEXT NOT NULL DEFAULT '' CHECK (color_texto = '' OR color_texto GLOB '{_HEX6}'),
  tono_a TEXT NOT NULL DEFAULT '' CHECK (tono_a = '' OR tono_a GLOB '{_HEX6}'),
  tono_b TEXT NOT NULL DEFAULT '' CHECK (tono_b = '' OR tono_b GLOB '{_HEX6}'),
  texto_lista TEXT NOT NULL DEFAULT '' CHECK (texto_lista = '' OR texto_lista GLOB '{_HEX6}'),
  {_COMUNES}
)""",
    *rubros.sql_inicial(),
    "ALTER TABLE linea ADD COLUMN rubro TEXT NOT NULL DEFAULT ''",
)

# 0.2.3: cómo se compara el precio de cada producto. "unidad": se vende entero (una botella de 1,25 L
# vale lo que vale la botella); "medida": se vende suelto o al corte y conviene ver el kilo o el litro.
#   producto.precio_por    lo que se eligió para ese producto ('' = todavía nada: lo deduce la app)
#   rubro.precio_por       lo habitual del rubro (sirve cuando no hay otra pista)
#   linea.precio_por       lo que se le propone a ese renglón, y de dónde salió (precio_por_origen)
#   linea.precio_por_ia    lo que dijo la IA (queda aparte: se puede volver a mirar)
_ELEGIBLE = "IN ('unidad', 'medida')"
ESQUEMA_V4 = (
    f"ALTER TABLE producto ADD COLUMN precio_por TEXT NOT NULL DEFAULT '' "
    f"CHECK (precio_por = '' OR precio_por {_ELEGIBLE})",
    f"ALTER TABLE rubro ADD COLUMN precio_por TEXT NOT NULL DEFAULT 'unidad' CHECK (precio_por {_ELEGIBLE})",
    f"ALTER TABLE linea ADD COLUMN precio_por TEXT NOT NULL DEFAULT '' "
    f"CHECK (precio_por = '' OR precio_por {_ELEGIBLE})",
    f"ALTER TABLE linea ADD COLUMN precio_por_ia TEXT NOT NULL DEFAULT '' "
    f"CHECK (precio_por_ia = '' OR precio_por_ia {_ELEGIBLE})",
    "ALTER TABLE linea ADD COLUMN precio_por_origen TEXT NOT NULL DEFAULT '' "
    "CHECK (precio_por_origen IN ('', 'vos', 'producto', 'aprendido', 'ia', 'rubro'))",
    *rubros.sql_precio_por(),
)

ESQUEMAS = (ESQUEMA_V1, ESQUEMA_V2, ESQUEMA_V3, ESQUEMA_V4)

# La 0.2.1 original dejó bases «de esquema 3» sin estas columnas de colores (la 0.2.2 sí las trae).
# Al actualizar se completan solo las que falten, para que las dos formas lleguen igual al esquema 4.
_COLORES_V3 = (
    ("clave", "TEXT NOT NULL DEFAULT ''"),
    ("color_defecto", f"TEXT NOT NULL DEFAULT '' CHECK (color_defecto = '' OR color_defecto GLOB '{_HEX6}')"),
    ("color_texto", f"TEXT NOT NULL DEFAULT '' CHECK (color_texto = '' OR color_texto GLOB '{_HEX6}')"),
    ("tono_a", f"TEXT NOT NULL DEFAULT '' CHECK (tono_a = '' OR tono_a GLOB '{_HEX6}')"),
    ("tono_b", f"TEXT NOT NULL DEFAULT '' CHECK (tono_b = '' OR tono_b GLOB '{_HEX6}')"),
    ("texto_lista", f"TEXT NOT NULL DEFAULT '' CHECK (texto_lista = '' OR texto_lista GLOB '{_HEX6}')"),
)


def _completar_colores_v3(con) -> None:
    tiene = {c[1] for c in con.execute('PRAGMA table_info("rubro")')}
    for columna, definicion in _COLORES_V3:
        if columna not in tiene:
            con.execute(f"ALTER TABLE rubro ADD COLUMN {columna} {definicion}")
    for letra, clave in rubros.CLAVES.items():
        con.execute("UPDATE rubro SET clave = ? WHERE letra = ? AND clave = ''", (clave, letra))


class ErrorDatos(Exception):
    """Un problema que se le puede mostrar tal cual a la persona."""


# ---------------------------------------------------------------- texto y plata

def limpiar(texto: str) -> str:
    return " ".join((texto or "").split())


def normalizar(texto: str) -> str:
    """Para buscar sin que importen mayúsculas, acentos ni la ñ."""
    descompuesto = unicodedata.normalize("NFD", limpiar(texto).casefold())
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def centavos_de_texto(texto: str) -> int:
    """'3800' o '3800,50' -> centavos. No acepta separador de miles."""
    texto = (texto or "").strip()
    if not texto:
        raise ErrorDatos("Falta el precio.")
    if not re.fullmatch(r"[0-9]{1,8}([.,][0-9]{0,2})?", texto):
        raise ErrorDatos("Ese precio no se entiende. Ejemplo: 3800 o 3800,50")
    centavos = int(Decimal(texto.replace(",", ".")) * 100)
    if centavos <= 0:
        raise ErrorDatos("El precio no puede ser cero.")
    return centavos


def miles(texto: str) -> str:
    """Pone los puntos de miles a lo que se va escribiendo: '3800,5' -> '3.800,5'."""
    entero, coma, decimales = texto.partition(",")
    entero = f"{int(entero or 0):,}".replace(",", ".")
    return entero + coma + decimales


def pesos(centavos: int) -> str:
    entero, resto = divmod(centavos, 100)
    texto = miles(str(entero))
    if resto:
        texto += f",{resto:02d}"
    return f"$\u00a0{texto}"  # espacio duro: el "$" nunca queda solo en un renglón


def teclear(actual: str, tecla: str, enteros: int = 8, decimales: int = 2) -> str:
    """Lo que queda escrito después de tocar una tecla del teclado propio."""
    if tecla == "borrar":
        return actual[:-1]
    if tecla == ",":
        if "," in actual or not decimales:
            return actual
        return (actual or "0") + ","
    if "," in actual:
        return actual + tecla if len(actual.split(",")[1]) < decimales else actual
    if actual == "0":
        return tecla
    return actual + tecla if len(actual) < enteros else actual


# ---------------------------------------------------------------- presentaciones

def _corto(numero: Decimal) -> str:
    return format(numero.normalize(), "f").replace(".", ",")


def contenido_de_texto(texto: str, unidad: str) -> int:
    """Tamaño escrito + unidad -> gramos o mililitros (entero)."""
    if unidad not in UNIDADES:
        raise ErrorDatos("Elegí g, kg, ml o L.")
    if not re.fullmatch(r"[0-9]{1,6}([.,][0-9]{0,3})?", texto or ""):
        raise ErrorDatos("Ese tamaño no se entiende.")
    valor = Decimal(texto.replace(",", ".")) * UNIDADES[unidad][1]
    if valor <= 0:
        raise ErrorDatos("El tamaño no puede ser cero.")
    if valor != int(valor):
        raise ErrorDatos("En g o ml el tamaño va sin coma.")
    return int(valor)


def tamano_para_escribir(contenido: int | None, unidad: str | None) -> str:
    if contenido is None:
        return ""
    return _corto(Decimal(contenido) / UNIDADES[unidad][1])


def describir(unidades: int, contenido: int | None, unidad: str | None) -> str:
    if contenido is None:
        return "1 unidad" if unidades == 1 else f"{unidades} unidades"
    tamano = tamano_para_escribir(contenido, unidad) + " " + ("L" if unidad == "l" else unidad)
    return tamano if unidades == 1 else f"{unidades} × {tamano}"


def _dividir(a: int, b: int) -> int:
    return (2 * a + b) // (2 * b)


def por_unidad(centavos: int, unidades: int) -> int:
    return _dividir(centavos, unidades)


def por_medida(centavos: int, unidades: int, contenido: int | None, unidad: str | None):
    """(centavos por kilo o por litro, 'kg' | 'L'), o None si no hay tamaño."""
    if contenido is None:
        return None
    nombre = "kg" if UNIDADES[unidad][0] == "g" else "L"
    return _dividir(centavos * 1000, unidades * contenido), nombre


PRECIO_POR = ("unidad", "medida")


def resumen_unitario(centavos: int, unidades: int, contenido, unidad, precio_por: str) -> str:
    """«cada una $X» si es un bulto, y el precio del kilo o del litro solo si el producto se
    compara por medida (un botellón de 1,25 L se compara por botella, no por litro)."""
    partes = []
    if unidades > 1:
        partes.append(f"cada una {pesos(por_unidad(centavos, unidades))}")
    medida = por_medida(centavos, unidades, contenido, unidad) if precio_por == "medida" else None
    if medida:
        partes.append(f"el {'kilo' if medida[1] == 'kg' else 'litro'} {pesos(medida[0])}")
    return " · ".join(partes)


def cambio_grande(anterior: int, nuevo: int) -> bool:
    """Más de 1,5 veces para arriba o para abajo: probablemente conviene mirar de nuevo."""
    return 2 * nuevo > 3 * anterior or 3 * nuevo < 2 * anterior


def porcentaje(anterior: int, nuevo: int) -> int:
    return round((nuevo - anterior) * 100 / anterior)


# ---------------------------------------------------------------- base de datos

def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _nuevo_id() -> str:
    return str(uuid.uuid4())


def _borrar(ruta: str) -> None:
    for sufijo in ("", "-journal", "-wal", "-shm"):
        try:
            os.remove(ruta + sufijo)
        except FileNotFoundError:
            pass


def _columnas(con) -> dict:
    tablas = [f[0] for f in con.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    return {t: {c[1] for c in con.execute(f'PRAGMA table_info("{t}")')} for t in tablas}


def _verificar(con) -> None:
    """Se asegura de que un archivo sea de verdad una copia sana de NegocIA."""
    no_es = ErrorDatos("Ese archivo no es una copia de NegocIA.")
    version = con.execute("PRAGMA user_version").fetchone()[0]
    if version > VERSION_ESQUEMA:
        raise ErrorDatos("Esa copia es de una versión más nueva de NegocIA.")
    if version < 1:
        raise no_es
    if con.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger', 'view')").fetchone():
        raise no_es
    with closing(sqlite3.connect(":memory:")) as modelo:
        for esquema in ESQUEMAS[:version]:  # una copia vieja se compara con su versión
            for sentencia in esquema:
                modelo.execute(sentencia)
        if _columnas(con) != _columnas(modelo):
            raise no_es
    if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ErrorDatos("La copia está dañada.")
    if con.execute("PRAGMA foreign_key_check").fetchone():
        raise ErrorDatos("La copia está dañada.")


class Base:
    def __init__(self, ruta: str):
        self.ruta = os.path.abspath(ruta)
        os.makedirs(os.path.dirname(self.ruta), exist_ok=True)
        self._preparar()

    def _fotos(self) -> list[str]:
        """Los datos de antes de cada restauración, del más viejo al más nuevo."""
        carpeta, nombre = os.path.split(self.ruta)
        prefijo = nombre + ".antes."
        numeradas = sorted(
            (int(f[len(prefijo):]), os.path.join(carpeta, f)) for f in os.listdir(carpeta)
            if f.startswith(prefijo) and f[len(prefijo):].isdigit())
        viejo = self.ruta + ".antes_de_restaurar"  # el nombre que usaba la 0.1
        return ([viejo] if os.path.exists(viejo) else []) + [ruta for _, ruta in numeradas]

    @contextmanager
    def _con(self):
        """Una conexión por operación: se confirma entera o no se guarda nada."""
        con = sqlite3.connect(self.ruta, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys = ON")
            with con:
                yield con
        finally:
            con.close()

    def _preparar(self) -> None:
        """Crea las tablas o las actualiza. Si algo falla, queda todo como estaba."""
        with self._con() as con:
            version = con.execute("PRAGMA user_version").fetchone()[0]
        if version > VERSION_ESQUEMA:
            raise ErrorDatos("Los datos son de una versión más nueva de NegocIA.")
        if version == VERSION_ESQUEMA:
            return
        if version:  # antes de actualizar, guardar cómo estaba
            with closing(sqlite3.connect(self.ruta)) as origen, \
                    closing(sqlite3.connect(f"{self.ruta}.version{version}")) as destino:
                origen.backup(destino)
        with self._con() as con:
            con.execute("BEGIN")
            if version == 3:
                _completar_colores_v3(con)
            for esquema in ESQUEMAS[version:VERSION_ESQUEMA]:
                for sentencia in esquema:
                    con.execute(sentencia)
            con.execute(f"PRAGMA user_version = {VERSION_ESQUEMA}")

    def _filas(self, sql: str, datos=()) -> list[dict]:
        with self._con() as con:
            return [dict(f) for f in con.execute(sql, datos)]

    def _fila(self, sql: str, datos=()) -> dict | None:
        filas = self._filas(sql, datos)
        return filas[0] if filas else None

    def _insertar(self, con, tabla: str, valores: dict) -> str:
        ahora = _ahora()
        valores = {"id": _nuevo_id(), **valores, "creado_en": ahora, "modificado_en": ahora}
        columnas = ", ".join(valores)
        marcas = ", ".join("?" for _ in valores)
        con.execute(f"INSERT INTO {tabla} ({columnas}) VALUES ({marcas})", list(valores.values()))
        return valores["id"]

    def _cambiar(self, con, tabla: str, id_: str, valores: dict) -> None:
        asignaciones = ", ".join(f"{c} = ?" for c in valores)
        con.execute(
            f"UPDATE {tabla} SET {asignaciones}, modificado_en = ?, version = version + 1 WHERE id = ?",
            [*valores.values(), _ahora(), id_])

    # ----- productos

    def producto(self, id_: str) -> dict | None:
        return self._fila("SELECT * FROM producto WHERE id = ?", (id_,))

    def buscar_productos(self, texto: str = "", limite: int = 30,
                         rubro: str | None = None) -> list[dict]:
        """rubro: None = todos, "" = los que no tienen rubro, o una letra."""
        buscado = normalizar(texto)
        palabras = buscado.split()
        filtro, datos_filtro = ("", [])
        if rubro is not None:
            filtro, datos_filtro = " AND p.categoria = ?", [rubro]
        if not palabras:  # sin texto: los que se tocaron hace menos
            return self._filas(
                f"""SELECT p.* FROM producto p
                   LEFT JOIN presentacion s ON s.producto_id = p.id
                   LEFT JOIN precio x ON x.presentacion_id = s.id AND x.anulado_en IS NULL
                   WHERE p.activo = 1{filtro} GROUP BY p.id
                   ORDER BY MAX(COALESCE(x.creado_en, p.creado_en)) DESC LIMIT ?""",
                [*datos_filtro, limite])
        # instr y no LIKE: así un "%" o un "_" escritos se buscan tal cual
        condiciones = " AND ".join("instr(p.busqueda, ?) > 0" for _ in palabras)
        return self._filas(
            f"""SELECT p.* FROM producto p WHERE p.activo = 1{filtro} AND {condiciones}
                ORDER BY instr(p.busqueda, ?) != 1, p.busqueda LIMIT ?""",
            [*datos_filtro, *palabras, buscado, limite])

    def rubros(self) -> list[dict]:
        """Los rubros, en el orden de las teclas de VERITAS."""
        return self._filas("SELECT * FROM rubro ORDER BY orden, letra")

    def cambiar_precio_por_del_rubro(self, letra: str, precio_por: str) -> None:
        """Lo habitual de ese rubro: «unidad» o «medida». Sirve cuando un producto no tiene otra pista."""
        if precio_por not in PRECIO_POR:
            raise ErrorDatos("Elegí «por unidad» o «por kilo o litro».")
        with self._con() as con:
            if not con.execute("SELECT 1 FROM rubro WHERE letra = ?", (letra,)).fetchone():
                raise ErrorDatos("Ese rubro no existe.")
            con.execute("UPDATE rubro SET precio_por = ?, modificado_en = ?, version = version + 1 "
                        "WHERE letra = ?", (precio_por, _ahora(), letra))  # (la clave es «letra», no «id»)

    def letras(self) -> list[str]:
        return [r["letra"] for r in self.rubros()]

    def contar_por_rubro(self) -> dict:
        """{letra: cantidad, "": sin rubro} de los productos que se ven."""
        letras = self.letras()
        cuenta = {f["categoria"]: f["n"] for f in self._filas(
            "SELECT categoria, COUNT(*) AS n FROM producto WHERE activo = 1 GROUP BY categoria")}
        return {**{letra: cuenta.get(letra, 0) for letra in letras},
                "": sum(n for c, n in cuenta.items() if c not in letras)}

    def sin_rubro(self) -> list[dict]:
        """Los productos para clasificar, el más reciente primero."""
        return self.buscar_productos("", 100000, rubro="")

    def producto_con_nombre(self, nombre: str) -> dict | None:
        """El producto visible que se llama exactamente así (sin contar acentos ni mayúsculas)."""
        buscado = normalizar(nombre)
        for p in self._filas("SELECT * FROM producto WHERE activo = 1"):
            if normalizar(p["nombre"]) == buscado:
                return p
        return None

    def crear_producto(self, nombre: str) -> str:
        """Si ya hay uno con ese nombre devuelve ese (y lo vuelve a mostrar si estaba oculto)."""
        nombre = limpiar(nombre)
        if not nombre:
            raise ErrorDatos("El producto necesita un nombre.")
        buscado = normalizar(nombre)
        with self._con() as con:
            for f in con.execute("SELECT id, nombre, activo FROM producto ORDER BY activo DESC"):
                if normalizar(f["nombre"]) == buscado:
                    if not f["activo"]:
                        self._cambiar(con, "producto", f["id"], {"activo": 1})
                    return f["id"]
            return self._insertar(con, "producto", {"nombre": nombre, "busqueda": buscado})

    def editar_producto(self, id_: str, **cambios) -> None:
        permitidos = {"nombre", "marca", "categoria", "codigo_barras", "observaciones", "activo",
                      "precio_por"}
        if not cambios or set(cambios) - permitidos:
            raise ValueError("campos no permitidos")
        if cambios.get("precio_por", "") not in ("", *PRECIO_POR):
            raise ErrorDatos("Elegí «por unidad» o «por kilo o litro».")
        cambios = {c: limpiar(v) if isinstance(v, str) else v for c, v in cambios.items()}
        with self._con() as con:
            if cambios.get("categoria", "") and not con.execute(
                    "SELECT 1 FROM rubro WHERE letra = ?", (cambios["categoria"],)).fetchone():
                raise ErrorDatos("Ese rubro no existe.")
            actual = con.execute("SELECT * FROM producto WHERE id = ?", (id_,)).fetchone()
            if not actual:
                raise ErrorDatos("Ese producto ya no está.")
            nombre = cambios.get("nombre", actual["nombre"])
            if not nombre:
                raise ErrorDatos("El producto necesita un nombre.")
            if "nombre" in cambios:
                for f in con.execute("SELECT nombre FROM producto WHERE id != ?", (id_,)):
                    if normalizar(f["nombre"]) == normalizar(nombre):
                        raise ErrorDatos("Ya hay otro producto con ese nombre.")
            marca = cambios.get("marca", actual["marca"])
            cambios["busqueda"] = normalizar(f"{nombre} {marca}")
            self._cambiar(con, "producto", id_, cambios)
            if cambios.get("activo") == 0:  # lo que estaba "listo" en un recibo se vuelve a mirar
                con.execute("UPDATE linea SET estado = 'pendiente', modificado_en = ?, "
                            "version = version + 1 WHERE producto_id = ? AND estado = 'lista'",
                            (_ahora(), id_))

    # ----- presentaciones

    def presentacion(self, id_: str) -> dict | None:
        return self._fila("SELECT * FROM presentacion WHERE id = ?", (id_,))

    def presentaciones(self, producto_id: str) -> list[dict]:
        return self._filas(
            "SELECT * FROM presentacion WHERE producto_id = ? AND activo = 1 ORDER BY creado_en",
            (producto_id,))

    def _equivalente(self, con, producto_id, unidades, contenido, unidad, salvo=None):
        familia = UNIDADES[unidad][0] if unidad else None
        for f in con.execute(
                "SELECT * FROM presentacion WHERE producto_id = ? ORDER BY activo DESC", (producto_id,)):
            otra = UNIDADES[f["unidad"]][0] if f["unidad"] else None
            if f["id"] != salvo and (f["unidades"], f["contenido"], otra) == (unidades, contenido, familia):
                return f
        return None

    def _revisar_presentacion(self, unidades, contenido, unidad):
        if not isinstance(unidades, int) or not 1 <= unidades <= 9999:
            raise ErrorDatos("Las unidades van de 1 a 9999.")
        if (contenido is None) != (unidad is None):
            raise ErrorDatos("El tamaño necesita número y unidad.")
        if contenido is not None and (unidad not in UNIDADES or contenido <= 0):
            raise ErrorDatos("Revisá el tamaño.")

    def crear_presentacion(self, producto_id: str, unidades: int = 1,
                           contenido: int | None = None, unidad: str | None = None) -> str:
        self._revisar_presentacion(unidades, contenido, unidad)
        with self._con() as con:
            igual = self._equivalente(con, producto_id, unidades, contenido, unidad)
            if igual:
                if not igual["activo"]:
                    self._cambiar(con, "presentacion", igual["id"], {"activo": 1})
                return igual["id"]
            return self._insertar(con, "presentacion", {
                "producto_id": producto_id, "unidades": unidades,
                "contenido": contenido, "unidad": unidad})

    def editar_presentacion(self, id_: str, unidades: int, contenido, unidad) -> None:
        self._revisar_presentacion(unidades, contenido, unidad)
        with self._con() as con:
            actual = con.execute("SELECT * FROM presentacion WHERE id = ?", (id_,)).fetchone()
            if not actual:
                raise ErrorDatos("Esa presentación ya no está.")
            if self._equivalente(con, actual["producto_id"], unidades, contenido, unidad, salvo=id_):
                raise ErrorDatos("Este producto ya tiene una presentación igual.")
            self._cambiar(con, "presentacion", id_,
                          {"unidades": unidades, "contenido": contenido, "unidad": unidad})
            con.execute("UPDATE linea SET estado = 'pendiente', modificado_en = ?, "
                        "version = version + 1 WHERE presentacion_id = ? AND estado = 'lista'",
                        (_ahora(), id_))

    def cantidad_de_precios(self, presentacion_id: str) -> int:
        return self._fila("SELECT COUNT(*) AS n FROM precio WHERE presentacion_id = ?",
                          (presentacion_id,))["n"]

    # ----- proveedores

    def proveedor(self, id_: str) -> dict | None:
        return self._fila("SELECT * FROM proveedor WHERE id = ?", (id_,))

    def buscar_proveedores(self, texto: str = "") -> list[dict]:
        """Primero los que se usaron hace menos."""
        palabras = normalizar(texto).split()
        todos = self._filas(
            """SELECT v.* FROM proveedor v
               LEFT JOIN precio x ON x.proveedor_id = v.id
               WHERE v.activo = 1 GROUP BY v.id
               ORDER BY MAX(COALESCE(x.creado_en, v.creado_en)) DESC""")
        return [v for v in todos if all(p in v["busqueda"] for p in palabras)]

    def crear_proveedor(self, nombre: str) -> str:
        nombre = limpiar(nombre)
        if not nombre:
            raise ErrorDatos("El proveedor necesita un nombre.")
        buscado = normalizar(nombre)
        with self._con() as con:
            f = con.execute("SELECT id, activo FROM proveedor WHERE busqueda = ?", (buscado,)).fetchone()
            if f:
                if not f["activo"]:
                    self._cambiar(con, "proveedor", f["id"], {"activo": 1})
                return f["id"]
            return self._insertar(con, "proveedor", {"nombre": nombre, "busqueda": buscado})

    def editar_proveedor(self, id_: str, **cambios) -> None:
        permitidos = {"nombre", "contacto", "telefono", "observaciones", "activo"}
        if not cambios or set(cambios) - permitidos:
            raise ValueError("campos no permitidos")
        cambios = {c: limpiar(v) if isinstance(v, str) else v for c, v in cambios.items()}
        with self._con() as con:
            if "nombre" in cambios:
                if not cambios["nombre"]:
                    raise ErrorDatos("El proveedor necesita un nombre.")
                cambios["busqueda"] = normalizar(cambios["nombre"])
                if con.execute("SELECT 1 FROM proveedor WHERE busqueda = ? AND id != ?",
                               (cambios["busqueda"], id_)).fetchone():
                    raise ErrorDatos("Ya hay otro proveedor con ese nombre.")
            self._cambiar(con, "proveedor", id_, cambios)

    # ----- precios

    def registrar_precio(self, presentacion_id: str, proveedor_id: str, fecha: date, centavos: int,
                         tipo: str = "compra", disponibilidad: str = "sin_dato",
                         hoy: date | None = None) -> str:
        with self._con() as con:
            return self._insertar_precio(con, presentacion_id, proveedor_id, fecha, centavos,
                                         tipo, disponibilidad, hoy)

    def _insertar_precio(self, con, presentacion_id, proveedor_id, fecha, centavos, tipo,
                         disponibilidad="sin_dato", hoy=None, **otros) -> str:
        if type(centavos) is not int or centavos <= 0:
            raise ErrorDatos("El precio tiene que ser mayor que cero.")
        if tipo not in TIPOS or disponibilidad not in DISPONIBILIDAD:
            raise ValueError("tipo o disponibilidad inválidos")
        if fecha > (hoy or date.today()):
            raise ErrorDatos("La fecha no puede ser futura. Revisá la fecha del teléfono.")
        return self._insertar(con, "precio", {
            "presentacion_id": presentacion_id, "proveedor_id": proveedor_id,
            "fecha": fecha.isoformat(), "centavos": centavos, "tipo": tipo,
            "disponibilidad": disponibilidad, **otros})

    def anular_precio(self, id_: str, motivo: str = "") -> None:
        with self._con() as con:
            f = con.execute("SELECT anulado_en FROM precio WHERE id = ?", (id_,)).fetchone()
            if not f:
                raise ErrorDatos("Ese precio ya no está.")
            if not f["anulado_en"]:
                self._cambiar(con, "precio", id_,
                              {"anulado_en": _ahora(), "anulado_motivo": limpiar(motivo)})

    _PRECIOS = """
        SELECT x.*, v.nombre AS proveedor, s.producto_id, s.unidades, s.contenido, s.unidad
        FROM precio x
        JOIN proveedor v ON v.id = x.proveedor_id
        JOIN presentacion s ON s.id = x.presentacion_id
    """
    # Manda la fecha del comprobante; a igual fecha, lo último que se cargó.
    _ORDEN = " ORDER BY x.fecha DESC, x.creado_en DESC, x.rowid DESC"

    def historial(self, producto_id: str) -> list[dict]:
        """Todos los precios del producto, anulados incluidos, del más nuevo al más viejo."""
        return self._filas(self._PRECIOS + " WHERE s.producto_id = ?" + self._ORDEN, (producto_id,))

    def referencia(self, presentacion_id: str, proveedor_id: str | None = None,
                   tipo: str = "compra") -> dict | None:
        """Con qué comparar un precio nuevo. En orden: mismo proveedor y mismo tipo,
        mismo tipo de cualquiera, y si no, lo último que haya."""
        base = self._PRECIOS + " WHERE x.presentacion_id = ? AND x.anulado_en IS NULL"
        intentos = [(" AND x.tipo = ?", [tipo]), ("", [])]
        if proveedor_id:
            intentos.insert(0, (" AND x.proveedor_id = ? AND x.tipo = ?", [proveedor_id, tipo]))
        for condicion, datos_extra in intentos:
            f = self._fila(base + condicion + self._ORDEN + " LIMIT 1", [presentacion_id, *datos_extra])
            if f:
                return f
        return None

    def ultima_compra(self, presentacion_id: str) -> dict | None:
        return self._fila(
            self._PRECIOS + " WHERE x.presentacion_id = ? AND x.anulado_en IS NULL AND x.tipo = 'compra'"
            + self._ORDEN + " LIMIT 1", (presentacion_id,))

    def por_proveedor(self, presentacion_id: str) -> list[dict]:
        """El precio vigente de cada proveedor, del más barato al más caro."""
        vigentes = {}
        for f in self._filas(
                self._PRECIOS + " WHERE x.presentacion_id = ? AND x.anulado_en IS NULL" + self._ORDEN,
                (presentacion_id,)):
            vigentes.setdefault(f["proveedor_id"], f)
        return sorted(vigentes.values(), key=lambda f: f["centavos"])

    def ultimo_del_producto(self, producto_id: str) -> dict | None:
        """Para la lista de inicio: la última compra y, si no hubo, la última oferta."""
        vigentes = [f for f in self.historial(producto_id) if not f["anulado_en"]]
        compras = [f for f in vigentes if f["tipo"] == "compra"]
        return (compras or vigentes or [None])[0]

    # ----- ajustes

    def ajuste(self, clave: str, por_defecto: str = "") -> str:
        f = self._fila("SELECT valor FROM ajuste WHERE clave = ?", (clave,))
        return f["valor"] if f else por_defecto

    def guardar_ajuste(self, clave: str, valor: str) -> None:
        with self._con() as con:
            con.execute("INSERT OR REPLACE INTO ajuste (clave, valor) VALUES (?, ?)", (clave, valor))

    # ----- copias de seguridad

    def copia(self) -> bytes:
        temporal = self.ruta + ".copia"
        _borrar(temporal)
        try:
            with closing(sqlite3.connect(self.ruta)) as origen, closing(sqlite3.connect(temporal)) as destino:
                origen.backup(destino)
            with open(temporal, "rb") as archivo:
                return archivo.read()
        finally:
            _borrar(temporal)

    def copia_hecha(self) -> None:
        self.guardar_ajuste("ultima_copia", _ahora())

    def precios_sin_copiar(self) -> int:
        """Precios cargados o anulados después de la última copia guardada."""
        return self._fila("SELECT COUNT(*) AS n FROM precio WHERE modificado_en > ?",
                          (self.ajuste("ultima_copia"),))["n"]

    def totales(self) -> dict:
        with self._con() as con:
            return self._contar(con)

    @staticmethod
    def _contar(con) -> dict:
        uno = lambda sql: con.execute(sql).fetchone()[0]
        return {
            "productos": uno("SELECT COUNT(*) FROM producto WHERE activo = 1"),
            "proveedores": uno("SELECT COUNT(*) FROM proveedor WHERE activo = 1"),
            "precios": uno("SELECT COUNT(*) FROM precio WHERE anulado_en IS NULL"),
            "ultima_fecha": uno("SELECT MAX(fecha) FROM precio WHERE anulado_en IS NULL"),
        }

    def _escribir_temporal(self, contenido: bytes) -> str:
        if not contenido or not contenido.startswith(b"SQLite format 3\x00"):
            raise ErrorDatos("Ese archivo no es una copia de NegocIA.")
        temporal = self.ruta + ".revisar"
        _borrar(temporal)
        with open(temporal, "wb") as archivo:
            archivo.write(contenido)
        return temporal

    def revisar_copia(self, contenido: bytes) -> dict:
        """Mira un archivo sin tocar los datos actuales y devuelve qué tiene adentro."""
        temporal = self._escribir_temporal(contenido)
        try:
            with closing(sqlite3.connect(temporal)) as con:
                _verificar(con)
                return self._contar(con)
        except sqlite3.DatabaseError:
            raise ErrorDatos("La copia está dañada.") from None
        finally:
            _borrar(temporal)

    def _pisar_con(self, contenido: bytes) -> None:
        temporal = self._escribir_temporal(contenido)
        try:
            with closing(sqlite3.connect(temporal)) as origen, closing(sqlite3.connect(self.ruta)) as destino:
                origen.backup(destino)
        finally:
            _borrar(temporal)
        self._preparar()

    def restaurar(self, contenido: bytes) -> None:
        """Reemplaza todo por la copia. Antes guarda lo que había, para poder volver
        (y si se restaura dos veces seguidas, se puede volver paso a paso)."""
        self.revisar_copia(contenido)
        previo = self.copia()
        fotos = self._fotos()
        ultimo = int(fotos[-1].rsplit(".", 1)[1]) if fotos and fotos[-1].rsplit(".", 1)[1].isdigit() else 0
        destino = f"{self.ruta}.antes.{ultimo + 1}"
        parcial = destino + ".nuevo"
        with open(parcial, "wb") as archivo:
            archivo.write(previo)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(parcial, destino)
        self._pisar_con(contenido)
        for vieja in self._fotos()[:-5]:
            os.remove(vieja)

    def hay_restauracion_para_deshacer(self) -> bool:
        return bool(self._fotos())

    def deshacer_restauracion(self) -> None:
        fotos = self._fotos()
        if not fotos:
            raise ErrorDatos("No hay nada para deshacer.")
        with open(fotos[-1], "rb") as archivo:
            contenido = archivo.read()
        self.revisar_copia(contenido)
        self._pisar_con(contenido)
        os.remove(fotos[-1])
