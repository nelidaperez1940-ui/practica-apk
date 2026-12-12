"""Pantallas para importar un recibo leído por la IA y revisarlo antes de guardar."""

from datetime import date

import flet as ft

import aprender
import datos as d
import importar
import pantallas_datos

ESTIRAR = ft.CrossAxisAlignment.STRETCH
ESTADOS = {"pendiente": "para revisar", "confirmada": "guardado", "rechazada": "anulado"}


def columna(espacio=8) -> ft.Column:
    return ft.Column(spacing=espacio, tight=True, horizontal_alignment=ESTIRAR)


def fecha_larga(iso) -> str:
    return f"{date.fromisoformat(iso):%d/%m/%Y}" if iso else ""


def con_icono(app, icono, texto, tamano, color, negrita=False) -> ft.Row:
    # íconos y no símbolos escritos: hay letras que no los tienen y salen como cuadraditos
    return ft.Row([ft.Icon(icono, size=app.t(tamano + 2), color=color),
                   app.txt(texto, tamano, negrita, color=color, expand=True)],
                  spacing=6, vertical_alignment=ft.CrossAxisAlignment.START)


def carteles(app, textos) -> ft.Container:
    return ft.Container(
        ft.Column([con_icono(app, ft.Icons.WARNING_AMBER, t, 16, ft.Colors.ON_ERROR_CONTAINER)
                   for t in textos], spacing=8, tight=True, horizontal_alignment=ESTIRAR),
        padding=12, border_radius=12, bgcolor=ft.Colors.ERROR_CONTAINER)


# ------------------------------------------------------------------ traer el JSON

def entrada(app):
    copiado = app.txt("", 17, True, color=ft.Colors.PRIMARY)

    async def copiar():
        await ft.Clipboard().set(importar.pedido(app.base.rubros()))
        copiado.value = "Copiado. Pegalo en la IA con la foto."

    async def pegar():
        importar_texto(app, await ft.Clipboard().get())

    async def archivo():
        elegidos = await ft.FilePicker().pick_files(
            dialog_title="Elegí el JSON", allow_multiple=False, with_data=True)
        if not elegidos:
            return
        contenido = elegidos[0].bytes
        if contenido is None and elegidos[0].path:
            with open(elegidos[0].path, "rb") as f:
                contenido = f.read(1_000_000)
        try:
            texto = (contenido or b"").decode("utf-8-sig")
        except UnicodeDecodeError:
            raise d.ErrorDatos("Ese archivo no es un texto JSON.") from None
        importar_texto(app, texto)

    app.abrir("Recibo con IA", [
        app.txt("1. Copiá el pedido y pegalo en Gemini o Claude, con la foto del recibo.", 18),
        app.boton("Copiar el pedido", copiar, icono=ft.Icons.CONTENT_COPY),
        copiado,
        app.txt("2. Copiá la respuesta de la IA y volvé acá.", 18),
        app.boton("PEGAR RESPUESTA", pegar, True, ft.Icons.CONTENT_PASTE),
        app.boton("Abrir un archivo", archivo, icono=ft.Icons.FILE_OPEN),
        app.boton("Pegar a mano", lambda: a_mano(app)),
        ft.Divider(),
        app.boton("Recibos anteriores", lambda: anteriores(app), icono=ft.Icons.RECEIPT_LONG),
    ])


def a_mano(app):
    campo = app.campo("Pegá acá la respuesta", multiline=True, min_lines=3, max_lines=5,
                      autofocus=True, capitalization=ft.TextCapitalization.NONE)
    app.abrir("Pegar a mano", [app.arriba(campo),
                               app.boton("Leer", lambda: importar_texto(app, campo.value), True)])


def importar_texto(app, texto):
    lectura = importar.leer(texto)

    def crear():
        mostrar(app.recibos.crear(texto, lectura))

    def mostrar(id_):
        del app.page.views[1:]  # "atrás" desde la revisión vuelve al inicio
        revisar(app, id_)

    igual = next((r for r in app.recibos.todos(200)
                  if r["huella"] == lectura["huella"] and r["estado"] != "rechazada"
                  and (r["estado"] == "pendiente" or app.recibos.con_precios_vigentes(r["id"]))), None)
    if not igual:
        crear()
    elif igual["estado"] == "pendiente":
        mostrar(igual["id"])
        app.avisar("Ya lo habías pegado", "Te abro el que estaba sin terminar.")
    else:
        app.preguntar("Este recibo ya está guardado",
                      "Si lo cargás de nuevo, los precios van a quedar dos veces en el historial.",
                      "Cargar igual", crear)


def anteriores(app):
    lista = columna()

    def pintar():
        filas = []
        for orden, r in enumerate(app.recibos.todos()):
            quien = r["proveedor"] or r["proveedor_texto"] or "Sin proveedor"
            detalle = f"{r['renglones']} renglones · {ESTADOS[r['estado']]}"
            if r["estado"] == "pendiente" and r["guardados"]:
                detalle += f" · faltan {r['faltan']}"
            filas.append(app.fila(f"{quien} · {fecha_larga(r['fecha']) or 'sin fecha'}", [detalle],
                                  lambda r=r: revisar(app, r["id"]), tono=orden))
        lista.controls = filas or [app.apagado("Todavía no importaste ningún recibo.", 18)]
        app.page.update()

    app.abrir("Recibos", [lista], al_volver=pintar)
    pintar()


# ------------------------------------------------------------------ revisar el recibo

def renglon_recibo(app, linea, orden=0) -> ft.Container:
    detalles = []
    if linea["presentacion_id"]:
        como = d.describir(linea["s_unidades"], linea["s_contenido"], linea["s_unidad"])
        detalles.append(f"Es: {linea['producto']} · {como}")
    precio = d.pesos(linea["centavos"]) if linea["centavos"] else "sin precio"
    estado = "anulada" if linea["estado"] == "guardada" and linea["anulado"] else linea["estado"]
    if estado == "pendiente":
        if not linea["presentacion_id"]:
            marca = "Falta el producto"
        elif not linea["centavos"]:
            marca = "Falta el precio"
        else:
            marca = "Tocá para revisar"
    else:
        marca = {"lista": "Listo", "guardada": "Guardado", "descartada": "Descartado",
                 "anulada": "Precio anulado"}[estado]
    icono = {"pendiente": ft.Icons.ERROR_OUTLINE, "descartada": ft.Icons.CANCEL,
             "anulada": ft.Icons.CANCEL}.get(estado, ft.Icons.CHECK_CIRCLE)
    rubro = linea["p_categoria"] or linea["rubro"]
    tinta = app.tinta(rubro)  # sobre un rubro de color, todo va con la letra que contrasta
    color = tinta or (ft.Colors.ERROR if estado == "pendiente" else ft.Colors.PRIMARY)
    fila = app.fila(linea["descripcion"], detalles, lambda: revisar_renglon(app, linea["id"]),
                    rubro=rubro, tono=orden,
                    extra=[app.txt(precio, 22, True, color=tinta),
                           con_icono(app, icono, marca, 17, color, True)])
    fila.opacity = 0.5 if estado in ("descartada", "anulada") and not tinta else 1
    return fila


def revisar(app, id_):
    cuerpo, pie = columna(), columna()

    def pintar():
        r = app.recibos.uno(id_)
        lineas = app.recibos.lineas(id_)
        abierta = r["estado"] == "pendiente"
        partes = []
        avisos = (app.recibos.duplicados(id_) if abierta else []) + r["avisos"]
        if avisos:
            partes.append(carteles(app, avisos))
        if not abierta:
            partes.append(app.txt(f"Recibo {ESTADOS[r['estado']]}", 20, True))
        dice = f"El papel dice: {r['proveedor_texto']}" if r["proveedor_texto"] else ""
        partes.append(app.fila(
            r["proveedor"] or "Elegir proveedor", ["Proveedor" if r["proveedor"] else dice],
            (lambda: elegir_proveedor(app, id_)) if abierta else None, elegido=not r["proveedor"]))
        partes.append(app.fila(
            fecha_larga(r["fecha"]) or "Elegir fecha", ["Fecha del comprobante"],
            (lambda: elegir_fecha()) if abierta else None, elegido=not r["fecha"]))
        if abierta:
            partes.append(app.opciones({"compra": "Compra", "oferta": "Oferta"}, r["tipo"],
                                       lambda t: cambiar(tipo=t)))
        else:
            partes.append(app.apagado({"compra": "Compra", "oferta": "Oferta"}.get(r["tipo"], "")))
        if r["numero"] or r["total"]:
            partes.append(app.apagado(" · ".join(x for x in (
                f"N° {r['numero']}" if r["numero"] else "",
                f"Total {d.pesos(r['total'])}" if r["total"] else "") if x)))
        partes.append(app.txt(f"Renglones ({len(lineas)})", 20, True))
        partes += [renglon_recibo(app, l, orden) for orden, l in enumerate(lineas)]
        if r["estado"] != "rechazada":
            partes += [ft.Container(height=12), app.boton("Anular este recibo", anular)]
        cuerpo.controls = partes

        listas = sum(l["estado"] == "lista" for l in lineas)
        pendientes = sum(l["estado"] == "pendiente" for l in lineas)
        pie.controls = []
        if abierta and listas:
            pie.controls = [app.boton(f"GUARDAR {listas} PRECIO{'S' if listas > 1 else ''}",
                                      guardar, True, ft.Icons.CHECK)]
        elif abierta and pendientes:
            pie.controls = [app.apagado(f"Faltan revisar {pendientes}. Tocá cada uno.", 17)]
        elif abierta:
            pie.controls = [app.boton("Cerrar recibo", cerrar, True)]
        app.page.update()

    def cambiar(**cambios):
        app.recibos.cambiar(id_, **cambios)
        pintar()

    def elegir_fecha():
        actual = app.recibos.uno(id_)["fecha"]
        app.pedir_fecha(date.fromisoformat(actual) if actual else date.today(),
                        lambda dia: cambiar(fecha=dia.isoformat()))

    def guardar():
        r = app.recibos.uno(id_)
        lineas = app.recibos.lineas(id_)
        listas = sum(l["estado"] == "lista" for l in lineas)
        quedan = sum(l["estado"] == "pendiente" for l in lineas)
        if not (r["proveedor_id"] and r["fecha"] and r["tipo"]):
            app.avisar("Falta algo", "Elegí proveedor, fecha y si es compra u oferta.")
            return

        def hacer():
            cuantos = app.recibos.confirmar(id_)
            aviso = f"Se guardaron {cuantos} precio{'s' if cuantos > 1 else ''}"
            aviso += f". Falta revisar {quedan}." if quedan else f" de {r['proveedor'] or 'el proveedor'}."
            app.ir_al_inicio(aviso)

        texto = (f"{r['proveedor']}\n{fecha_larga(r['fecha'])}\n"
                 f"{'Compra' if r['tipo'] == 'compra' else 'Oferta'}")
        if quedan:
            texto += f"\n\nQuedan {quedan} sin revisar para después."
        dudas = app.recibos.duplicados(id_)
        if dudas:
            texto += "\n\nOJO: " + " ".join(dudas)
        app.preguntar(f"¿Guardar {listas} precio{'s' if listas > 1 else ''}?", texto, "Guardar", hacer)

    def cerrar():
        app.recibos.cerrar(id_)
        app.ir_al_inicio("Recibo cerrado.")

    def anular():
        def hacer():
            app.recibos.anular(id_)
            app.ir_al_inicio("Se anuló el recibo.")
        app.preguntar("¿Anular este recibo?",
                      "Los precios que se hayan guardado de este recibo dejan de contar.",
                      "Anular", hacer)

    app.abrir("Revisar recibo", [cuerpo], pie=[pie], al_volver=pintar)
    pintar()


def elegir_proveedor(app, id_):
    dice = app.recibos.uno(id_)["proveedor_texto"]
    nombre = app.campo("¿Qué proveedor?", on_change=app.seguro(lambda: pintar()))
    lista = columna()

    def elegir(proveedor_id):
        app.recibos.cambiar(id_, proveedor_id=proveedor_id)
        app.atras()

    def pintar():
        texto = d.limpiar(nombre.value)
        proveedores = app.base.buscar_proveedores(texto)
        lista.controls = [app.fila(v["nombre"], accion=lambda v=v: elegir(v["id"]), tono=i)
                          for i, v in enumerate(proveedores)]
        nuevo = texto or dice
        if nuevo and not any(v["busqueda"] == d.normalizar(nuevo) for v in proveedores):
            lista.controls.append(app.boton(
                f"Crear «{nuevo}»", lambda: elegir(app.base.crear_proveedor(nuevo)), True))
        app.page.update()

    app.abrir("Proveedor", [app.arriba(nombre), lista], al_volver=pintar)
    pintar()


# ------------------------------------------------------------------ revisar un renglón

def presentacion_que_coincide(app, producto_id, linea):
    """La presentación que corresponde a lo que dice el recibo, si no hay dudas."""
    presentaciones = app.base.presentaciones(producto_id)
    if linea["contenido"] is None and (linea["unidades"] or 1) == 1:
        return presentaciones[0]["id"] if len(presentaciones) == 1 else None
    familia = lambda u: d.UNIDADES[u][0] if u else None
    for p in presentaciones:
        if (p["unidades"], p["contenido"], familia(p["unidad"])) == (
                linea["unidades"] or 1, linea["contenido"], familia(linea["unidad"])):
            return p["id"]
    return None


def revisar_renglon(app, linea_id):
    cuerpo, pie = columna(), columna()
    nivel = len(app.page.views) + 1  # hasta esta pantalla inclusive

    def pintar():
        linea = app.recibos.linea(linea_id)
        imp = app.recibos.uno(linea["importacion_id"])
        editable = imp["estado"] == "pendiente" and linea["estado"] != "guardada"
        partes = [app.apagado("En el recibo dice:"), app.txt(linea["descripcion"], 22, True)]
        if linea["cantidad"]:
            partes.append(app.apagado(f"Cantidad: {linea['cantidad'].replace('.', ',')}"))
        if (linea["unidades"] or 1) > 1 or linea["contenido"]:  # lo que la IA entendió del bulto
            partes.append(app.apagado("La IA leyó que cada uno trae: "
                                      + d.describir(linea["unidades"] or 1, linea["contenido"],
                                                    linea["unidad"])))
        avisos = app.recibos.avisos(linea)
        if avisos and linea["estado"] != "guardada":
            partes.append(carteles(app, avisos))

        partes.append(app.fila(
            linea["producto"] or "Elegir producto", ["Producto"],
            (lambda: elegir_producto(app, linea_id, nivel)) if editable else None,
            elegido=not linea["producto_id"]))
        if editable and not linea["producto_id"]:
            for p in app.recibos.parecidos(linea["descripcion"]):
                partes.append(app.boton(f"¿Es «{p['nombre']}»?",
                                        lambda p=p: poner_producto(app, linea_id, p["id"], nivel)))
        partes.append(fila_rubro(app, linea, editable, linea_id))
        if linea["producto_id"]:
            como = (d.describir(linea["s_unidades"], linea["s_contenido"], linea["s_unidad"])
                    if linea["presentacion_id"] else "Elegir cómo viene")
            partes.append(app.fila(
                como, ["Cómo viene"],
                (lambda: elegir_presentacion(app, linea_id, nivel)) if editable else None,
                elegido=not linea["presentacion_id"]))
        partes.append(fila_precio_por(app, linea, editable, linea_id))
        unitario = (d.resumen_unitario(linea["centavos"], linea["s_unidades"], linea["s_contenido"],
                                       linea["s_unidad"], linea["precio_por"] or "unidad")
                    if linea["presentacion_id"] and linea["centavos"] else "")
        partes.append(app.fila(
            d.pesos(linea["centavos"]) if linea["centavos"] else "Escribir precio",
            ["Precio de cada uno", unitario],
            (lambda: escribir_precio(app, linea_id)) if editable else None,
            elegido=not linea["centavos"]))
        if editable and linea["alternativo"] and linea["alternativo"] != linea["centavos"]:
            partes.append(app.boton(f"Usar {d.pesos(linea['alternativo'])}",
                                    lambda: cambiar(centavos=linea["alternativo"])))
        if editable and linea["estado"] != "descartada":
            partes.append(app.boton("Descartar este renglón", lambda: terminar("descartada")))
        cuerpo.controls = partes
        pie.controls = [app.boton("ESTÁ BIEN", lambda: terminar("lista"), True, ft.Icons.CHECK)] \
            if editable else []
        app.page.update()

    def cambiar(**cambios):
        app.recibos.cambiar_linea(linea_id, **cambios)
        pintar()

    def terminar(estado):
        app.recibos.cambiar_linea(linea_id, estado=estado)
        app.volver_a(nivel - 1)

    app.abrir("Renglón", [cuerpo], pie=[pie], al_volver=pintar)
    pintar()


def fila_rubro(app, linea, editable, linea_id):
    """El rubro del renglón: si el producto ya tiene uno es ese; si no, el que propuso la IA
    (o el que se elija) se le pone al producto cuando se guarda el recibo."""
    del_producto = linea["p_categoria"]
    rubro = del_producto or linea["rubro"]
    if del_producto:
        detalle = "Rubro del producto"
        def cambiar():
            pantallas_datos.elegir_rubro(
                app, rubro, lambda letra: app.base.editar_producto(linea["producto_id"], categoria=letra),
                "Rubro del producto", linea["producto"])
    else:
        detalle = ("Rubro · se le pone al producto cuando guardes" if rubro
                   else "Rubro · elegilo si querés")
        def cambiar():
            pantallas_datos.elegir_rubro(
                app, rubro, lambda letra: app.recibos.cambiar_linea(linea_id, rubro=letra),
                "Rubro", linea["descripcion"])
    return app.fila(app.etiqueta(rubro), [detalle], cambiar if editable else None, rubro=rubro)


def fila_precio_por(app, linea, editable, linea_id):
    """Cómo se compara el precio de este renglón y de dónde salió. Si el producto ya tiene una elección
    propia, corregirla acá la corrige en el producto; si no, queda para el renglón y se le pone al
    producto cuando se guarda el recibo."""
    valor = linea["precio_por"] or "unidad"
    detalle = app.recibos.explicar_precio_por(linea)
    if linea["p_precio_por"]:
        def poner(nuevo):
            app.base.editar_producto(linea["producto_id"], precio_por=nuevo)
            app.recibos.recalcular_precio_por(linea_id)

        def cambiar():
            elegir_precio_por_del_renglon(app, linea["p_precio_por"], poner, linea, True)
    else:
        def cambiar():
            elegir_precio_por_del_renglon(app, "" if linea["precio_por_origen"] != "vos" else valor,
                              lambda nuevo: app.recibos.cambiar_linea(linea_id, precio_por=nuevo),
                              linea, False)
    return app.fila("Precio " + aprender.NOMBRES[valor], [detalle, "Tocá para cambiarlo" if editable else ""],
                    cambiar if editable else None)


def elegir_precio_por_del_renglon(app, actual, al_elegir, linea, permitir_dejar):
    pantallas_datos.elegir_precio_por(app, actual, al_elegir, "Cómo comparar",
                                      linea["producto"] or linea["descripcion"], permitir_dejar)


def poner_producto(app, linea_id, producto_id, nivel):
    linea = app.recibos.linea(linea_id)
    presentacion_id = presentacion_que_coincide(app, producto_id, linea)
    app.recibos.cambiar_linea(linea_id, producto_id=producto_id, presentacion_id=presentacion_id)
    app.volver_a(nivel)
    if not presentacion_id:
        elegir_presentacion(app, linea_id, nivel)


def elegir_producto(app, linea_id, nivel):
    """El nombre arranca con lo que leyó la IA: se puede dejar igual o corregir un detalle.
    Si se crea con ese nombre, el recibo siguiente lo reconoce solo."""
    linea = app.recibos.linea(linea_id)
    leido = "" if linea["descripcion"].startswith("(") else linea["descripcion"]
    nombre = app.campo("¿Qué producto?", leido, on_change=app.seguro(lambda: pintar()))
    lista = columna()

    def elegir(producto_id):
        poner_producto(app, linea_id, producto_id, nivel)

    def pintar():
        texto = d.limpiar(nombre.value)
        productos = app.base.buscar_productos(texto, 5) if texto else []
        parecidos = not productos
        if parecidos:  # con palabras sueltas del texto, por si el nombre completo no coincide
            productos = app.recibos.parecidos(texto or linea["descripcion"], 5)
        lista.controls = ([app.apagado("Se parecen:", 16)] if parecidos and productos else [])
        lista.controls += [app.fila(p["nombre"], accion=lambda p=p: elegir(p["id"]),
                                    rubro=p["categoria"], tono=i) for i, p in enumerate(productos)]
        if texto and not app.base.producto_con_nombre(texto):
            lista.controls.append(app.boton(
                f"Crear «{texto}»", lambda: elegir(app.base.crear_producto(texto)), True))
        app.page.update()

    app.abrir("Producto", [app.arriba(nombre), app.apagado(f"En el recibo dice: {linea['descripcion']}"),
                           lista], al_volver=pintar)
    pintar()


def elegir_presentacion(app, linea_id, nivel):
    linea = app.recibos.linea(linea_id)
    producto = app.base.producto(linea["producto_id"])

    def elegir(presentacion_id):
        app.recibos.cambiar_linea(linea_id, presentacion_id=presentacion_id)
        app.volver_a(nivel)

    def otra():
        leido = {"unidades": linea["unidades"] or 1, "contenido": linea["contenido"],
                 "unidad": linea["unidad"]}
        app.pantalla_presentacion(
            producto, lambda u, c, m: elegir(app.base.crear_presentacion(producto["id"], u, c, m)),
            actual=leido)

    existentes = app.base.presentaciones(producto["id"])
    if not existentes:
        otra()
        return
    filas = [app.fila(d.describir(p["unidades"], p["contenido"], p["unidad"]),
                      accion=lambda p=p: elegir(p["id"])) for p in existentes]
    app.abrir("¿Cómo viene?", [app.txt(producto["nombre"], 22, True),
                              app.apagado(f"El recibo dice: {linea['descripcion']}"), *filas,
                              app.boton("Viene de otra forma", otra)])


def escribir_precio(app, linea_id):
    linea = app.recibos.linea(linea_id)
    e = {"texto": ""}
    visor = app.txt("", 36, True, text_align=ft.TextAlign.CENTER)
    nota = app.txt("", 16, text_align=ft.TextAlign.CENTER)
    antes = f"Ahora: {d.pesos(linea['centavos'])}" if linea["centavos"] else "Precio de cada uno"

    def pintar(error=""):
        visor.value = "$ " + d.miles(e["texto"])
        nota.value = error or antes
        nota.color = ft.Colors.ERROR if error else None
        app.page.update()

    def tocar(tecla):
        e["texto"] = d.teclear(e["texto"], tecla)
        pintar()

    def listo():
        try:
            centavos = d.centavos_de_texto(e["texto"])
        except d.ErrorDatos as error:
            pintar(str(error))
            return
        app.recibos.cambiar_linea(linea_id, centavos=centavos)
        app.atras()

    app.abrir("Precio", [app.txt(linea["descripcion"], 20, True)],
              pie=[visor, nota, app.teclado(tocar), app.boton("Listo", listo, True)])
    pintar()
