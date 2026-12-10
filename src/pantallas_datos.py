"""Pantallas de rubros (colores) y de exportar / importar los datos en JSON."""

from __future__ import annotations

from datetime import datetime

import flet as ft

import datos as d
import exportar


def columna(espacio=8) -> ft.Column:
    return ft.Column(spacing=espacio, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


# ------------------------------------------------------------------ rubros

def boton_rubro(app, r, al_tocar, marcado=False, detalle=True) -> ft.Container:
    """La tecla de un rubro: su color, su letra y, si se pide, qué incluye. Sin alto fijo: si el
    texto crece (letra grande en Ajustes y en Android) la tecla crece, nunca se corta."""
    e = app.estilos[r["letra"]]
    cuerpo = [app.txt(f"{r['letra']} · {r['nombre']}", 19, True, color=e["texto"])]
    if detalle and r["incluye"]:
        cuerpo.append(app.txt(r["incluye"], 14, color=e["texto"]))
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


def rubros(app):
    """Las diez teclas con lo que incluye cada una, como en VERITAS."""
    filas = []
    for i, r in enumerate(app.rubros.values()):
        detalles = [r["incluye"], f"No va acá: {r['no_va']}" if r["no_va"] else "",
                    f"Criterio: {r['criterio']}" if r["criterio"] else ""]
        filas.append(app.fila(f"{r['letra']} · {r['nombre']}", detalles, rubro=r["letra"], tono=i))
    app.abrir("Rubros", [
        app.apagado("Son las teclas de VERITAS. Para cambiar un color o un texto, exportá los datos "
                    "en JSON, pedíselo a una IA y restauralo.", 16), *filas])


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


def confirmar(app, plan):
    """Muestra qué cambiaría el JSON y deja aplicarlo."""
    if not plan["cambios"]:
        app.avisar("No hay cambios", "Ese JSON es igual a lo que ya tenés.")
        return

    def aplicar():
        app.base.restaurar(plan["contenido"])
        app.reiniciar()
        app.avisar("Listo", "Se cargaron los cambios. Si algo no te gusta, en Ajustes tenés "
                            "«Deshacer la última restauración».")

    from pantallas_recibo import carteles  # (pantallas_recibo también usa este módulo)
    t = plan["totales"]
    cuerpo = []
    if plan["peligros"]:
        cuerpo.append(carteles(app, plan["peligros"]))
    cuerpo += [app.txt("Esto cambia:", 20, True), *[app.txt(x, 18) for x in plan["resumen"]],
               app.apagado(f"Quedarían {t['productos']} productos y {t['precios']} precios.", 16)]
    app.abrir("¿Aplicar los cambios?", cuerpo, pie=[
        app.boton("Aplicar los cambios", lambda: app.preguntar(
            "¿Reemplazar los datos?",
            "Se guarda una copia de cómo estaba, por si querés deshacerlo.", "Aplicar", aplicar),
            True, ft.Icons.CHECK),
        app.boton("No aplicar", app.atras)])
