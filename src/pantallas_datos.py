"""Pantallas de rubros (colores) y de exportar / importar los datos en JSON."""

from __future__ import annotations

from datetime import datetime

import flet as ft

import asyncio

import aprender
import datos as d
import exportar
import veritas


def columna(espacio=8) -> ft.Column:
    return ft.Column(spacing=espacio, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


# ------------------------------------------------------------------ rubros

def boton_rubro(app, r, al_tocar, marcado=False, detalle=True) -> ft.Container:
    """La tecla de un rubro: su color, su letra y, si se pide, qué incluye. Sin alto fijo: si el
    texto crece (letra grande en Ajustes y en Android) la tecla crece, nunca se corta."""
    e = app.estilos[r["letra"]]
    cuerpo = [app.txt(f"{r['letra']} · {r['nombre']}", 19, True, color=e["texto"])]
    if detalle:
        for rotulo, texto in (("", r["incluye"]), ("No va acá: ", r["no_va"]),
                              ("Criterio: ", r["criterio"])):
            if texto:
                cuerpo.append(app.txt(rotulo + texto, 14, color=e["texto"]))
    return ft.Container(
        ft.Column(cuerpo, spacing=2, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
        padding=ft.Padding.symmetric(horizontal=14, vertical=10 if detalle else 8), border_radius=14,
        ink=True, bgcolor=e["base"], border=ft.Border.all(5 if marcado else 1, e["texto"]),
        on_click=app.seguro(lambda: al_tocar(r["letra"])))


def teclas(app, al_elegir, actual="", detalle=True) -> ft.Column:
    return ft.Column([boton_rubro(app, r, al_elegir, r["letra"] == actual, detalle)
                      for r in app.rubros.values()],
                     spacing=8 if detalle else 6, tight=True,
                     horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


def elegir_rubro(app, actual, al_elegir, titulo="Rubro", sobre=None):
    """Una pantalla para elegir el rubro. al_elegir recibe la letra, o '' si se elige «sin rubro»."""
    def elegido(letra):
        al_elegir(letra)
        app.atras()

    cuerpo = [app.txt(sobre, 20, True)] if sobre else []
    cuerpo += [teclas(app, elegido, actual),
               app.boton("Sin rubro", lambda: elegido(""), icono=ft.Icons.CLOSE)]
    app.abrir(titulo, cuerpo)


# ------------------------------------------------------------------ cómo se compara el precio

def elegir_precio_por(app, actual, al_elegir, titulo="Cómo comparar", sobre=None,
                      permitir_dejar=False):
    """Una pantalla para elegir si el precio se mira por unidad entera o por kilo/litro.
    al_elegir recibe «unidad», «medida», o «» si se pide que decida la app (solo con permitir_dejar)."""
    def elegido(valor):
        al_elegir(valor)
        app.atras()

    def opcion(valor, nombre, detalle, tono):
        # sin símbolos raros (✓): algunas fuentes no los tienen y salen como un cuadradito
        marca = ["Elegido ahora"] if actual == valor else []
        return app.fila(nombre, [*marca, detalle], lambda: elegido(valor), elegido=actual == valor,
                        tono=tono)

    cuerpo = [app.txt(sobre, 20, True)] if sobre else []
    cuerpo += [
        opcion("unidad", "Por unidad entera",
               "Se vende entero: una botella (aunque sea de 1,25 L), un paquete, una lata, una caja. "
               "Vale lo que vale cada uno.", 0),
        opcion("medida", "Por kilo o litro",
               "Se vende suelto o al corte: fiambres, quesos, frutas, verduras, membrillo, batata, "
               "dulce suelto. Además muestra lo que vale el kilo o el litro.", 1)]
    if permitir_dejar:
        cuerpo.append(app.boton("Que decida la app", lambda: elegido(""), icono=ft.Icons.AUTO_AWESOME))
        cuerpo.append(app.apagado("La app lo deduce de tus otros productos, de lo que dijo la IA o del "
                                  "rubro.", 15))
    app.abrir(titulo, cuerpo)


def rubros(app):
    """Las diez teclas con lo que incluye cada una, como en VERITAS. Tocando una se elige cómo se
    compara el precio de lo que no tiene otra pista (por unidad entera o por kilo/litro)."""
    filas = columna(8)

    def poner(letra, valor):
        app.base.cambiar_precio_por_del_rubro(letra, valor)
        app.cargar_rubros()

    def pintar():
        filas.controls = []
        for i, r in enumerate(app.rubros.values()):
            detalles = [r["incluye"], f"No va acá: {r['no_va']}" if r["no_va"] else "",
                        f"Criterio: {r['criterio']}" if r["criterio"] else "",
                        "Precio " + aprender.NOMBRES[r["precio_por"]] + " · tocá para cambiarlo"]
            filas.controls.append(app.fila(
                f"{r['letra']} · {r['nombre']}", detalles,
                lambda r=r: elegir_precio_por(
                    app, r["precio_por"], lambda v, letra=r["letra"]: poner(letra, v), "Cómo comparar",
                    f"Lo habitual en {r['nombre']}"),
                rubro=r["letra"], tono=i))
        app.page.update()

    app.abrir("Rubros", [
        app.apagado("Son las teclas de VERITAS. Si algo cambió allá, traelo acá para que quede igual. "
                    "También podés cambiar colores y textos con el JSON de «Datos en JSON».", 16),
        app.boton("Traer los rubros de VERITAS", lambda: pantalla_veritas(app), True,
                  ft.Icons.SYNC_ALT), filas], al_volver=pintar)
    pintar()


def clasificar(app):
    """Los productos sin rubro, de a uno, con las teclas grandes."""
    pendientes = [p["id"] for p in app.base.sin_rubro()]
    if not pendientes:
        app.avisar("Está todo clasificado", "No hay productos sin rubro.")
        return
    e = {"i": 0}
    cuerpo = columna(10)

    def actual():
        while e["i"] < len(pendientes):
            p = app.base.producto(pendientes[e["i"]])
            if p and p["activo"] and not p["categoria"]:
                return p
            e["i"] += 1
        return None

    def poner(letra):
        p = actual()
        if p:
            app.base.editar_producto(p["id"], categoria=letra)
            e["i"] += 1
        pintar()

    def saltar():
        e["i"] += 1
        pintar()

    def pintar():
        p = actual()
        if not p:
            cuerpo.controls = [app.txt("Listo", 28, True),
                               app.apagado("No quedan productos para clasificar acá.", 18),
                               app.boton("Volver", app.atras, True)]
            app.page.update()
            return
        faltan = sum(1 for id_ in pendientes[e["i"]:] if (q := app.base.producto(id_))
                     and q["activo"] and not q["categoria"])
        ultimo = app.base.ultimo_del_producto(p["id"])
        detalle = f"Último precio: {d.pesos(ultimo['centavos'])} · {ultimo['proveedor']}" if ultimo else ""
        cuerpo.controls = [
            app.txt(p["nombre"], 24, True), app.apagado(" · ".join(x for x in (p["marca"], detalle) if x)),
            teclas(app, poner, detalle=False),
            app.boton("Saltar este", saltar, icono=ft.Icons.SKIP_NEXT),
            app.apagado(f"Faltan {faltan}", 16)]
        app.page.update()

    app.abrir("Clasificar", [cuerpo],
              acciones=[ft.IconButton(icon=ft.Icons.HELP_OUTLINE, icon_size=28,
                                      on_click=app.seguro(lambda: rubros(app)))])
    pintar()


# ------------------------------------------------------------------ JSON

def _bytes_de(archivo) -> bytes:
    contenido = archivo.bytes
    if contenido is None and archivo.path:
        with open(archivo.path, "rb") as f:
            contenido = f.read(exportar.LIMITE + 1)
    return contenido or b""


def pantalla_json(app):
    """Exportar los datos para que una IA los ordene, y cargar lo que devuelve."""
    e = {"alcance": "productos"}
    zona = columna(10)

    def texto() -> str:
        return exportar.crear(app.base, e["alcance"], f"NegocIA {app.version}")

    def nombre() -> str:
        return f"negocia-{'datos' if e['alcance'] == 'todo' else 'productos'}-{datetime.now():%Y-%m-%d-%H%M}.json"

    async def guardar():
        contenido = texto().encode("utf-8")
        ruta = await ft.FilePicker().save_file(
            dialog_title="Guardar el JSON", file_name=nombre(), src_bytes=contenido)
        if ruta or app.page.web:
            app.avisar("Archivo guardado", "Fijate que esté donde lo elegiste. Adjuntalo en la IA.")
        else:
            app.avisar("No se guardó", "Se canceló antes de elegir dónde guardarlo.")

    async def copiar():
        await ft.Clipboard().set(texto())
        app.avisar("Copiado", "Pegalo en la IA y decile qué querés. Después copiá su respuesta.")

    async def pegar():
        leer(await ft.Clipboard().get())

    async def archivo():
        elegidos = await ft.FilePicker().pick_files(
            dialog_title="Elegí el JSON", allow_multiple=False, with_data=True)
        if elegidos:
            try:
                leer(_bytes_de(elegidos[0]).decode("utf-8-sig"))
            except UnicodeDecodeError:
                raise d.ErrorDatos("Ese archivo no es un texto JSON.") from None

    def leer(texto_json):
        plan = exportar.revisar(app.base, texto_json)
        confirmar(app, plan)

    def pintar():
        zona.controls = [
            app.txt("1. Mandale los datos a la IA", 20, True),
            app.apagado("Después le pedís lo que quieras, por ejemplo: «ponele rubro a cada producto, "
                        "según la tabla de rubros».", 16),
            app.opciones({"productos": "Productos y rubros", "todo": "Todo"}, e["alcance"], elegir, 16),
            app.apagado("«Productos y rubros» es más liviano. «Todo» incluye precios, proveedores y "
                        "recibos." if e["alcance"] == "productos" else
                        "Incluye precios, proveedores y recibos: pesa más y es más fácil que la IA "
                        "se equivoque.", 15),
            app.boton("Copiar para pegar en la IA", copiar, True, ft.Icons.CONTENT_COPY),
            app.boton("Guardar como archivo", guardar, icono=ft.Icons.SAVE_ALT),
            ft.Divider(),
            app.txt("2. Cargá lo que te devolvió", 20, True),
            app.apagado("Antes de cambiar nada te muestro qué cambia, y después se puede deshacer.", 16),
            app.boton("PEGAR RESPUESTA", pegar, True, ft.Icons.CONTENT_PASTE),
            app.boton("Abrir un archivo", archivo, icono=ft.Icons.FILE_OPEN),
            app.boton("Pegar a mano", a_mano)]
        app.page.update()

    def elegir(alcance):
        e["alcance"] = alcance
        pintar()

    def a_mano():
        campo = app.campo("Pegá acá la respuesta", multiline=True, min_lines=3, max_lines=5,
                          autofocus=True, capitalization=ft.TextCapitalization.NONE)
        app.abrir("Pegar a mano", [app.arriba(campo),
                                   app.boton("Leer", lambda: leer(campo.value), True)])

    app.abrir("Datos en JSON", [zona])
    pintar()


def confirmar(app, plan, al_aplicar=None):
    """Muestra qué cambiaría el JSON y deja aplicarlo."""
    if not plan["cambios"]:
        app.avisar("No hay cambios", "Ese JSON es igual a lo que ya tenés.")
        return

    def aplicar():
        app.base.restaurar(plan["contenido"])
        if al_aplicar:
            al_aplicar()
        app.reiniciar()
        app.avisar("Listo", "Se cargaron los cambios. Si algo no te gusta, en Ajustes tenés "
                            "«Deshacer la última restauración».")

    from pantallas_recibo import carteles  # (pantallas_recibo también usa este módulo)
    t = plan["totales"]
    cuerpo = []
    if plan["peligros"] or plan.get("avisos"):
        cuerpo.append(carteles(app, [*plan["peligros"], *plan.get("avisos", [])]))
    cuerpo += [app.txt("Esto cambia:", 20, True), *[app.txt(x, 18) for x in plan["resumen"]],
               app.apagado(f"Quedarían {t['productos']} productos y {t['precios']} precios.", 16)]
    app.abrir("¿Aplicar los cambios?", cuerpo, pie=[
        app.boton("Aplicar los cambios", lambda: app.preguntar(
            "¿Reemplazar los datos?",
            "Se guarda una copia de cómo estaba, por si querés deshacerlo.", "Aplicar", aplicar),
            True, ft.Icons.CHECK),
        app.boton("No aplicar", app.atras)])


# ------------------------------------------------------------------ rubros de VERITAS

def pantalla_veritas(app):
    """Traer el JSON «veritas_rubros_v1»: por la red, pegado o desde un archivo."""
    direccion = app.campo("Dirección de VERITAS", app.base.ajuste("url_veritas"),
                          hint_text="192.168.1.20:5002", capitalization=ft.TextCapitalization.NONE,
                          keyboard_type=ft.KeyboardType.URL)

    def leer(texto):
        plan = veritas.revisar(app.base, texto)
        confirmar(app, plan, lambda: app.base.guardar_ajuste("rubros_veritas", d._ahora()))

    async def por_red():
        escrita = d.limpiar(direccion.value)
        texto = await asyncio.to_thread(veritas.traer, escrita)
        app.base.guardar_ajuste("url_veritas", escrita)
        leer(texto)

    async def pegar():
        leer(await ft.Clipboard().get())

    async def archivo():
        elegidos = await ft.FilePicker().pick_files(
            dialog_title="Elegí el JSON de VERITAS", allow_multiple=False, with_data=True)
        if elegidos:
            try:
                leer(_bytes_de(elegidos[0]).decode("utf-8-sig"))
            except UnicodeDecodeError:
                raise d.ErrorDatos("Ese archivo no es un texto JSON.") from None

    def a_mano():
        campo = app.campo("Pegá acá el JSON", multiline=True, min_lines=3, max_lines=5,
                          autofocus=True, capitalization=ft.TextCapitalization.NONE)
        app.abrir("Pegar a mano", [app.arriba(campo), app.boton("Leer", lambda: leer(campo.value), True)])

    ultima = app.base.ajuste("rubros_veritas")
    cuando = (f"Última vez: {datetime.fromisoformat(ultima).astimezone():%d/%m/%Y %H:%M}."
              if ultima else "Todavía no los trajiste.")
    app.abrir("Rubros de VERITAS", [
        app.arriba(direccion),
        app.boton("Traer desde VERITAS", por_red, True, ft.Icons.WIFI),
        app.apagado("La PC con VERITAS tiene que estar prendida y el celular en el mismo Wi-Fi. "
                    + cuando, 15),
        ft.Divider(),
        app.txt("Si no hay red", 20, True),
        app.apagado("En VERITAS, en /panel, tocá «JSON para NegocIA», copialo y:", 16),
        app.boton("PEGAR JSON", pegar, icono=ft.Icons.CONTENT_PASTE),
        app.boton("Abrir un archivo", archivo, icono=ft.Icons.FILE_OPEN),
        app.boton("Pegar a mano", a_mano),
        app.apagado("Antes de cambiar nada te muestro qué cambia. Los productos no se tocan, y "
                    "después se puede deshacer.", 15)])
