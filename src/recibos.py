"""Recibos importados: se guardan aparte y no cuentan como precios hasta que se confirman."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date

import aprender
import datos as d
from importar import MAXIMO_CENTAVOS


def _clave(linea: dict) -> tuple:
    return d.normalizar(linea["descripcion"]), linea["codigo"]


class Recibos:
    def __init__(self, base: d.Base):
        self.base = base

    # ----- leer

    def uno(self, id_: str) -> dict | None:
        r = self.base._fila(
            """SELECT i.*, v.nombre AS proveedor FROM importacion i
               LEFT JOIN proveedor v ON v.id = i.proveedor_id WHERE i.id = ?""", (id_,))
        if r:
            r["avisos"] = json.loads(r["avisos"])
        return r

    def todos(self, limite: int = 40) -> list[dict]:
        """Primero los que faltan revisar."""
        return self.base._filas(
            """SELECT i.*, v.nombre AS proveedor,
                      COUNT(l.id) AS renglones,
                      SUM(l.estado = 'guardada') AS guardados,
                      SUM(l.estado IN ('pendiente', 'lista')) AS faltan
               FROM importacion i
               LEFT JOIN proveedor v ON v.id = i.proveedor_id
               LEFT JOIN linea l ON l.importacion_id = i.id
               GROUP BY i.id
               ORDER BY i.estado != 'pendiente', i.creado_en DESC LIMIT ?""", (limite,))

    def por_revisar(self) -> int:
        return self.base._fila("SELECT COUNT(*) AS n FROM importacion WHERE estado = 'pendiente'")["n"]

    def con_precios_vigentes(self, id_: str) -> bool:
        return self.base._fila(
            """SELECT COUNT(*) AS n FROM linea l JOIN precio x ON x.id = l.precio_id
               WHERE l.importacion_id = ? AND x.anulado_en IS NULL""", (id_,))["n"] > 0

    _LINEAS = """
        SELECT l.*, p.nombre AS producto, p.activo AS p_activo, p.categoria AS p_categoria,
               p.precio_por AS p_precio_por,
               s.unidades AS s_unidades, s.contenido AS s_contenido, s.unidad AS s_unidad,
               x.anulado_en AS anulado
        FROM linea l
        LEFT JOIN producto p ON p.id = l.producto_id
        LEFT JOIN presentacion s ON s.id = l.presentacion_id
        LEFT JOIN precio x ON x.id = l.precio_id
    """

    def lineas(self, importacion_id: str) -> list[dict]:
        filas = self.base._filas(self._LINEAS + " WHERE l.importacion_id = ? ORDER BY l.orden",
                                 (importacion_id,))
        for f in filas:
            f["avisos"] = json.loads(f["avisos"])
        return filas

    def linea(self, id_: str) -> dict | None:
        f = self.base._fila(self._LINEAS + " WHERE l.id = ?", (id_,))
        if f:
            f["avisos"] = json.loads(f["avisos"])
        return f

    def avisos(self, linea: dict) -> list[str]:
        """Lo que la persona tiene que mirar antes de dar por bueno un renglón."""
        avisos = list(linea["avisos"])
        if not linea["presentacion_id"]:
            return avisos
        if linea["p_activo"] == 0:
            avisos.append("Ese producto estaba oculto: al guardar vuelve a mostrarse.")
        familia = lambda u: d.UNIDADES[u][0] if u else None
        distinto = (linea["unidades"] is not None and linea["unidades"] != linea["s_unidades"]) or (
            linea["contenido"] is not None
            and (linea["contenido"], familia(linea["unidad"]))
            != (linea["s_contenido"], familia(linea["s_unidad"])))
        if distinto:
            leido = d.describir(linea["unidades"] or 1, linea["contenido"], linea["unidad"])
            elegido = d.describir(linea["s_unidades"], linea["s_contenido"], linea["s_unidad"])
            avisos.append(f"El recibo parece decir {leido} y está elegido {elegido}.")
        imp = self.uno(linea["importacion_id"])
        if linea["centavos"] and imp["proveedor_id"] and linea["estado"] != "guardada":
            antes = self.base.referencia(linea["presentacion_id"], imp["proveedor_id"],
                                         imp["tipo"] or "compra")
            if antes and d.cambio_grande(antes["centavos"], linea["centavos"]):
                avisos.append(f"Cambio grande: antes {d.pesos(antes['centavos'])} ({antes['proveedor']}).")
        if linea["asignado"] == "equivalencia" and imp["proveedor_id"]:
            e = self._equivalencia_fila(imp["proveedor_id"], linea)
            if e and e["clave"] != d.normalizar(linea["descripcion"]):
                avisos.append(f"Con ese código antes decía «{e['descripcion']}».")
        return avisos

    def duplicados(self, importacion_id: str) -> list[str]:
        """Otros recibos que parecen ser el mismo."""
        este = self.uno(importacion_id)
        hallados = []
        otros = self.base._filas(
            """SELECT i.*, v.nombre AS proveedor FROM importacion i
               LEFT JOIN proveedor v ON v.id = i.proveedor_id
               WHERE i.id != ? AND i.estado != 'rechazada' ORDER BY i.creado_en""", (importacion_id,))
        for o in otros:
            if o["estado"] == "confirmada" and not self.con_precios_vigentes(o["id"]):
                continue  # se le anularon todos los precios: ya no cuenta
            mismo_proveedor = (este["proveedor_id"] and este["proveedor_id"] == o["proveedor_id"]) or (
                este["proveedor_texto"]
                and d.normalizar(este["proveedor_texto"]) == d.normalizar(o["proveedor_texto"]))
            if o["huella"] == este["huella"]:
                motivo = "tiene el mismo contenido"
            elif mismo_proveedor and este["numero"] and este["numero"] == o["numero"]:
                motivo = f"tiene el mismo número ({o['numero']})"
            elif mismo_proveedor and este["total"] and (este["fecha"], este["total"]) == (o["fecha"], o["total"]):
                motivo = "es del mismo día y por el mismo total"
            else:
                continue
            estado = "ya guardado" if o["estado"] == "confirmada" else "sin terminar de revisar"
            hallados.append(f"Otro recibo {estado} {motivo}.")
        return hallados

    # ----- equivalencias

    def _equivalencia_fila(self, proveedor_id: str, linea: dict) -> dict | None:
        """Solo coincidencia exacta de código o de descripción, nunca "parecidos".
        Si hay más de una posibilidad distinta no se elige ninguna."""
        base = """SELECT e.*, s.producto_id FROM equivalencia e
                  JOIN presentacion s ON s.id = e.presentacion_id
                  JOIN producto p ON p.id = s.producto_id
                  WHERE e.proveedor_id = ? AND p.activo = 1 AND s.activo = 1 AND """
        clave = d.normalizar(linea["descripcion"])
        if linea["codigo"]:
            filas = self.base._filas(base + "e.codigo = ?", (proveedor_id, linea["codigo"]))
            if not filas:
                filas = self.base._filas(base + "e.clave = ? AND e.codigo = ''", (proveedor_id, clave))
        else:
            filas = self.base._filas(base + "e.clave = ?", (proveedor_id, clave))
        if len({f["presentacion_id"] for f in filas}) != 1:
            return None
        return min(filas, key=lambda f: f["clave"] != clave)

    def _vincular(self, id_: str, auto_lista: bool = False) -> None:
        """Completa los renglones que ya se conocen de ese proveedor. Solo al crear el recibo
        (auto_lista) se dan por listos los que no tienen ninguna duda; después siempre los
        confirma la persona."""
        imp = self.uno(id_)
        lineas = self.lineas(id_)
        repetidas = {k for k, n in Counter(_clave(l) for l in lineas).items() if n > 1}
        for linea in lineas:
            if linea["asignado"] == "persona" or linea["estado"] in ("guardada", "descartada"):
                continue
            e = None
            if imp["proveedor_id"] and _clave(linea) not in repetidas:
                e = self._equivalencia_fila(imp["proveedor_id"], linea)
            with self.base._con() as con:
                self.base._cambiar(con, "linea", linea["id"], {
                    "producto_id": e["producto_id"] if e else None,
                    "presentacion_id": e["presentacion_id"] if e else None,
                    "asignado": "equivalencia" if e else "", "estado": "pendiente"})
            if not (e and auto_lista and not imp["dudoso"] and not linea["tocada"] and linea["centavos"]):
                continue
            nueva = self.linea(linea["id"])
            if self.base.referencia(nueva["presentacion_id"], imp["proveedor_id"],
                                    imp["tipo"] or "compra") and not self.avisos(nueva):
                with self.base._con() as con:
                    self.base._cambiar(con, "linea", linea["id"], {"estado": "lista"})

    # ----- escribir

    def crear(self, texto: str, lectura: dict) -> str:
        base = self.base
        clave = d.normalizar(lectura["proveedor"])
        letras = set(base.letras())
        with base._con() as con:
            proveedor = None
            if clave:
                proveedor = con.execute(
                    "SELECT id FROM proveedor WHERE busqueda = ? AND activo = 1", (clave,)).fetchone() \
                    or con.execute("SELECT proveedor_id AS id FROM alias_proveedor WHERE clave = ?",
                                   (clave,)).fetchone()
            id_ = base._insertar(con, "importacion", {
                "estado": "pendiente", "json_original": texto, "huella": lectura["huella"],
                "proveedor_id": proveedor["id"] if proveedor else None,
                "proveedor_texto": lectura["proveedor"], "tipo": lectura["tipo"],
                "fecha": lectura["fecha"], "numero": lectura["numero"], "total": lectura["total"],
                "impuestos": lectura["impuestos"], "dudoso": int(lectura["dudoso"]),
                "avisos": json.dumps(lectura["avisos"])})
            for orden, r in enumerate(lectura["renglones"]):
                campos = ("descripcion", "codigo", "unidades", "contenido", "unidad", "cantidad",
                          "centavos", "alternativo", "rubro")
                base._insertar(con, "linea", {"importacion_id": id_, "orden": orden,
                                              **{c: r[c] for c in campos},
                                              "avisos": json.dumps(r["avisos"])}
                               | {"rubro": r["rubro"] if r["rubro"] in letras else "",
                                  "precio_por_ia": r.get("precio_por", "")})
        self._vincular(id_, auto_lista=True)
        self._decidir(id_)
        return id_

    def _abierta(self, id_: str) -> dict:
        r = self.uno(id_)
        if not r or r["estado"] != "pendiente":
            raise d.ErrorDatos("Ese recibo ya está cerrado.")
        return r

    def cambiar(self, id_: str, **cambios) -> None:
        """Proveedor, tipo (compra u oferta) y fecha del recibo."""
        if not cambios or set(cambios) - {"proveedor_id", "tipo", "fecha"}:
            raise ValueError("campos no permitidos")
        actual = self._abierta(id_)
        if all(actual[c] == v for c, v in cambios.items()):
            return
        if any(l["estado"] == "guardada" for l in self.lineas(id_)):
            raise d.ErrorDatos("Ya se guardaron precios de este recibo. Para cambiar esto, "
                               "anulalo y pegalo de nuevo.")
        with self.base._con() as con:
            self.base._cambiar(con, "importacion", id_, cambios)
            clave = d.normalizar(actual["proveedor_texto"])
            if cambios.get("proveedor_id") and clave:  # recordar cómo lo nombra el comprobante
                con.execute("INSERT OR REPLACE INTO alias_proveedor (clave, proveedor_id) VALUES (?, ?)",
                            (clave, cambios["proveedor_id"]))
            if "proveedor_id" in cambios or "tipo" in cambios:
                # con otro proveedor o tipo cambian las comparaciones: se vuelve a dar el visto bueno
                con.execute("UPDATE linea SET estado = 'pendiente', modificado_en = ?, "
                            "version = version + 1 WHERE importacion_id = ? AND estado = 'lista'",
                            (d._ahora(), id_))
        if "proveedor_id" in cambios:
            self._vincular(id_)
            self._decidir(id_)

    # ----- cómo se compara el precio (por unidad entera o por kilo/litro)

    def _calcular_precio_por(self, linea: dict, muestras) -> tuple[str, str]:
        if linea["p_precio_por"]:
            return linea["p_precio_por"], "producto"
        texto = f"{linea['descripcion']} {linea['producto'] or ''}"
        return aprender.decidir(self.base, texto, linea["p_categoria"] or linea["rubro"],
                                linea["precio_por_ia"], muestras)

    def _decidir(self, importacion_id: str | None = None, linea_id: str | None = None,
                 forzar: bool = False) -> None:
        """Le pone a cada renglón la forma de comparar su precio que le toca. Lo que la persona eligió
        para ese renglón no se pisa, salvo que se pida (forzar)."""
        lineas = [self.linea(linea_id)] if linea_id else self.lineas(importacion_id)
        muestras = aprender.ejemplos(self.base)
        for l in lineas:
            if l["estado"] == "guardada" or (l["precio_por_origen"] == "vos" and not forzar):
                continue
            valor, origen = self._calcular_precio_por(l, muestras)
            if (valor, origen) != (l["precio_por"], l["precio_por_origen"]):
                with self.base._con() as con:
                    self.base._cambiar(con, "linea", l["id"],
                                       {"precio_por": valor, "precio_por_origen": origen})

    def recalcular_precio_por(self, linea_id: str) -> None:
        """Después de cambiar el producto, vuelve a mirar qué le toca a este renglón."""
        self._decidir(linea_id=linea_id, forzar=True)

    def explicar_precio_por(self, linea: dict) -> str:
        texto = f"{linea['descripcion']} {linea['producto'] or ''}"
        return aprender.explicar(self.base, linea["precio_por_origen"], texto,
                                 linea["p_categoria"] or linea["rubro"])

    def cambiar_linea(self, id_: str, **cambios) -> None:
        if not cambios or set(cambios) - {"producto_id", "presentacion_id", "centavos", "estado",
                                          "rubro", "precio_por"}:
            raise ValueError("campos no permitidos")
        linea = self.linea(id_)
        self._abierta(linea["importacion_id"])
        if linea["estado"] == "guardada":
            raise d.ErrorDatos("Ese renglón ya se guardó. Se anula desde la ficha del producto.")
        if cambios.get("rubro") and cambios["rubro"] not in self.base.letras():
            raise d.ErrorDatos("Ese rubro no existe.")
        if "precio_por" in cambios:
            if cambios["precio_por"] not in d.PRECIO_POR:
                raise d.ErrorDatos("Elegí «por unidad» o «por kilo o litro».")
            cambios["precio_por_origen"] = "vos"
        # el rubro y cómo se compara no cambian precios: no piden otro visto bueno
        solo_rubro = set(cambios) <= {"rubro", "precio_por", "precio_por_origen"}
        if "producto_id" in cambios or "presentacion_id" in cambios:
            cambios["asignado"] = "persona"
        # cualquier cambio de producto o precio obliga a volver a dar el visto bueno
        cambios.setdefault("estado", linea["estado"] if solo_rubro else "pendiente")
        nueva = {**linea, **cambios}
        if cambios["estado"] == "lista":
            presentacion = nueva["presentacion_id"] and self.base.presentacion(nueva["presentacion_id"])
            if not presentacion or presentacion["producto_id"] != nueva["producto_id"]:
                raise d.ErrorDatos("Falta elegir el producto y cómo viene.")
            if not nueva["centavos"] or not 0 < nueva["centavos"] <= MAXIMO_CENTAVOS:
                raise d.ErrorDatos("Falta el precio.")
        elif cambios["estado"] not in ("pendiente", "descartada"):
            raise ValueError("estado inválido")
        with self.base._con() as con:
            self.base._cambiar(con, "linea", id_, {**cambios, "tocada": 1})
        if "producto_id" in cambios and "precio_por" not in cambios:
            self._decidir(linea_id=id_, forzar=True)  # otro producto: su forma de comparar manda
        elif {"presentacion_id", "rubro"} & set(cambios):
            self._decidir(linea_id=id_)

    def confirmar(self, id_: str) -> int:
        """Pasa a precios los renglones listos. O se guardan todos o ninguno."""
        imp = self._abierta(id_)
        if not imp["proveedor_id"]:
            raise d.ErrorDatos("Falta elegir el proveedor.")
        if not imp["tipo"]:
            raise d.ErrorDatos("Falta elegir si es compra u oferta.")
        if not imp["fecha"]:
            raise d.ErrorDatos("Falta elegir la fecha.")
        todas = self.lineas(id_)
        listas = [l for l in todas if l["estado"] == "lista"]
        if not listas:
            raise d.ErrorDatos("No hay ningún renglón listo para guardar.")
        # la misma descripción apuntando a dos productos distintos: no se aprende ninguna
        destinos = defaultdict(set)
        for l in todas:
            if l["estado"] in ("lista", "guardada"):
                destinos[_clave(l)].add(l["presentacion_id"])
        base = self.base
        with base._con() as con:
            con.execute("BEGIN IMMEDIATE")
            for l in listas:
                precio = base._insertar_precio(
                    con, l["presentacion_id"], imp["proveedor_id"], date.fromisoformat(imp["fecha"]),
                    l["centavos"], imp["tipo"], impuestos=imp["impuestos"], origen="json")
                base._cambiar(con, "linea", l["id"], {"estado": "guardada", "precio_id": precio})
                con.execute("UPDATE producto SET activo = 1 WHERE id = ?", (l["producto_id"],))
                if l["rubro"]:  # solo completa: un rubro que el producto ya tiene no se pisa
                    con.execute(
                        "UPDATE producto SET categoria = ?, modificado_en = ?, version = version + 1 "
                        "WHERE id = ? AND categoria = '' AND EXISTS (SELECT 1 FROM rubro WHERE letra = ?)",
                        (l["rubro"], d._ahora(), l["producto_id"], l["rubro"]))
                if l["precio_por_origen"] in ("vos", "ia") and l["precio_por"]:
                    # lo que elegiste vos se guarda siempre; lo que propuso la IA, solo si el
                    # producto no tenía nada. Lo que deduce la app o el rubro no se guarda como elección.
                    nunca_pisar = "" if l["precio_por_origen"] == "vos" else " AND precio_por = ''"
                    con.execute(
                        "UPDATE producto SET precio_por = ?, modificado_en = ?, version = version + 1 "
                        "WHERE id = ?" + nunca_pisar, (l["precio_por"], d._ahora(), l["producto_id"]))
                if len(destinos[_clave(l)]) > 1:
                    self._olvidar(con, imp["proveedor_id"], l)
                elif l["descripcion"] != "(sin descripción)":
                    self._aprender(con, imp["proveedor_id"], l)
            faltan = con.execute(
                "SELECT COUNT(*) FROM linea WHERE importacion_id = ? AND estado = 'pendiente'",
                (id_,)).fetchone()[0]
            if not faltan:
                base._cambiar(con, "importacion", id_, {"estado": "confirmada"})
        return len(listas)

    def _aprender(self, con, proveedor_id: str, linea: dict) -> None:
        clave = d.normalizar(linea["descripcion"])
        existe = con.execute(
            "SELECT id FROM equivalencia WHERE proveedor_id = ? AND clave = ? AND codigo = ?",
            (proveedor_id, clave, linea["codigo"])).fetchone()
        valores = {"descripcion": linea["descripcion"], "presentacion_id": linea["presentacion_id"]}
        if existe:
            self.base._cambiar(con, "equivalencia", existe["id"], valores)
        else:
            self.base._insertar(con, "equivalencia", {
                "proveedor_id": proveedor_id, "clave": clave, "codigo": linea["codigo"], **valores})

    @staticmethod
    def _olvidar(con, proveedor_id: str, linea: dict) -> None:
        con.execute("DELETE FROM equivalencia WHERE proveedor_id = ? AND clave = ? AND codigo = ?",
                    (proveedor_id, d.normalizar(linea["descripcion"]), linea["codigo"]))

    def cerrar(self, id_: str) -> None:
        """No quedan renglones sin resolver: sacarlo de "para revisar"."""
        self._abierta(id_)
        lineas = self.lineas(id_)
        if any(l["estado"] in ("pendiente", "lista") for l in lineas):
            raise d.ErrorDatos("Todavía hay renglones sin resolver.")
        estado = "confirmada" if any(l["estado"] == "guardada" for l in lineas) else "rechazada"
        with self.base._con() as con:
            self.base._cambiar(con, "importacion", id_, {"estado": estado})

    def anular(self, id_: str) -> None:
        """Descarta el recibo; si ya había precios guardados, los anula. Lo aprendido se olvida
        solo si ningún otro recibo guardado lo enseñó también."""
        imp = self.uno(id_)
        with self.base._con() as con:
            for l in con.execute(
                    "SELECT * FROM linea WHERE importacion_id = ? AND precio_id IS NOT NULL",
                    (id_,)).fetchall():
                ahora = d._ahora()
                con.execute(
                    "UPDATE precio SET anulado_en = ?, anulado_motivo = 'se anuló el recibo', "
                    "modificado_en = ?, version = version + 1 WHERE id = ? AND anulado_en IS NULL",
                    (ahora, ahora, l["precio_id"]))
                clave = d.normalizar(l["descripcion"])
                otras = con.execute(
                    """SELECT o.descripcion FROM linea o JOIN importacion i ON i.id = o.importacion_id
                       WHERE o.estado = 'guardada' AND o.importacion_id != ? AND i.estado != 'rechazada'
                         AND i.proveedor_id = ? AND o.codigo = ? AND o.presentacion_id = ?""",
                    (id_, imp["proveedor_id"], l["codigo"], l["presentacion_id"])).fetchall()
                if not any(d.normalizar(o["descripcion"]) == clave for o in otras):
                    con.execute(
                        "DELETE FROM equivalencia WHERE proveedor_id = ? AND clave = ? AND codigo = ? "
                        "AND presentacion_id = ?",
                        (imp["proveedor_id"], clave, l["codigo"], l["presentacion_id"]))
            self.base._cambiar(con, "importacion", id_, {"estado": "rechazada"})

    # ----- ayuda para elegir

    def parecidos(self, descripcion: str, limite: int = 3) -> list[dict]:
        """Productos que comparten palabras. Son sugerencias: nunca se eligen solos."""
        palabras = re.findall(r"[a-z]{3,}", d.normalizar(descripcion))
        puntajes = []
        for p in self.base._filas("SELECT * FROM producto WHERE activo = 1"):
            propias = p["busqueda"].split()
            puntos = sum(len(x) for x in palabras
                         if any(y.startswith(x) or (len(y) >= 3 and x.startswith(y)) for y in propias))
            if puntos >= 4:
                puntajes.append((-puntos, p["busqueda"], p))
        return [p for *_, p in sorted(puntajes, key=lambda t: t[:2])[:limite]]
