"""NegocIA: las pantallas. Los datos están en datos.py.

Dos reglas de diseño:
  1. El teclado de Android no puede tapar lo que se escribe: cada campo de texto va
     arriba de todo, y para precios y tamaños hay un teclado propio (el de Android no aparece).
  2. Letra grande, que se puede agrandar o achicar en Ajustes.
"""

import asyncio
import inspect
import os
import traceback
from datetime import date, datetime, timedelta

import flet as ft

import aprender
import datos as d
import pantallas_datos
import pantallas_recibo
import rubros
from recibos import Recibos

VERSION = "0.2.3"
LETRAS = {"normal": ("Normal", 1.0), "grande": ("Grande", 1.15), "muy": ("Muy grande", 1.3)}
STOCK = {"mucho": "mucho stock", "poco": "poco stock", "nada": "sin stock", "sin_dato": ""}
DIAS_PRECIO_VIEJO = 30
ESTIRAR = ft.CrossAxisAlignment.STRETCH


def carpeta_datos() -> str:
    # En el teléfono Flet define la variable. En la compu usamos la misma carpeta que
    # usa "flet run", así no aparecen dos bases distintas.
    return os.getenv("FLET_APP_STORAGE_DATA") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), ".flet", "storage", "data")


def fecha_corta(iso: str) -> str:
    dia = date.fromisoformat(iso)
    return f"{dia:%d/%m}" if dia.year == date.today().year else f"{dia:%d/%m/%y}"


def dia_legible(dia: date) -> str:
    if dia == date.today():
        return "hoy"
    if dia == date.today() - timedelta(days=1):
        return "ayer"
    return fecha_corta(dia.isoformat())


def antiguedad(iso: str) -> str:
    dias = (date.today() - date.fromisoformat(iso)).days
    return f"VIEJO: hace {dias} días" if dias > DIAS_PRECIO_VIEJO else ""


def describir(p: dict) -> str:
    return d.describir(p["unidades"], p["contenido"], p["unidad"])


class App:
    def __init__(self, page: ft.Page, base: d.Base):
        self.page = page
        self.base = base
        self.recibos = Recibos(base)
        self.contador = 0
        self.version = VERSION
        self.cargar_rubros()
        letra = base.ajuste("letra", "grande")
        self.letra = letra if letra in LETRAS else "grande"

    # =============================================================== piezas

    def t(self, tamano: float) -> int:
        return round(tamano * LETRAS[self.letra][1])

    def txt(self, texto, tamano=18, negrita=False, **otros) -> ft.Text:
        return ft.Text(texto, size=self.t(tamano),
                       weight=ft.FontWeight.BOLD if negrita else None, **otros)

    def apagado(self, texto, tamano=16, **otros) -> ft.Text:
        return self.txt(texto, tamano, color=ft.Colors.ON_SURFACE_VARIANT, **otros)

    def campo(self, etiqueta: str, valor: str = "", **otros) -> ft.TextField:
        otros.setdefault("capitalization", ft.TextCapitalization.SENTENCES)
        return ft.TextField(label=etiqueta, value=valor, text_size=self.t(20),
                            label_style=ft.TextStyle(size=self.t(18)), **otros)

    @staticmethod
    def arriba(control) -> ft.Container:
        """Un respiro para que la etiqueta flotante del campo no quede cortada."""
        return ft.Container(control, padding=ft.Padding.only(top=8))

    def seguro(self, accion):
        """Envuelve un toque: si algo falla se muestra un cartel en vez de quedar mudo."""
        async def manejar(e=None):
            try:
                resultado = accion()
                if inspect.isawaitable(resultado):
                    await resultado
            except d.ErrorDatos as error:
                self.avisar("No se pudo", str(error))
            except Exception as error:  # lo inesperado también se tiene que ver
                traceback.print_exc()
                self.avisar("Algo falló", f"{type(error).__name__}: {error}\n\n"
                                          "Sacale una captura a este cartel.")
            self.page.update()
        return manejar

    def boton(self, texto, accion, principal=False, icono=None, alto=16, **otros):
        clase = ft.FilledButton if principal else ft.FilledTonalButton
        estilo = ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=12, vertical=alto),
                                shape=ft.RoundedRectangleBorder(radius=14))
        return clase(content=self.txt(texto, 19, True, text_align=ft.TextAlign.CENTER),
                     icon=icono, style=estilo, on_click=self.seguro(accion), **otros)

    def cargar_rubros(self):
        """Los rubros de la base, con sus colores listos para pintar."""
        self.rubros = {r["letra"]: r for r in self.base.rubros()}
        self.estilos = {letra: rubros.estilo(r["color"], r["color_texto"], r["tono_a"], r["tono_b"],
                                             r["texto_lista"])
                        for letra, r in self.rubros.items()}

    def tinta(self, letra):
        """El color de letra que se lee sobre los renglones de ese rubro (None: el de siempre)."""
        estilo = self.estilos.get(letra)
        return estilo["texto_fila"] if estilo else None

    def etiqueta(self, letra) -> str:
        return f"{letra} · {self.rubros[letra]['nombre']}" if letra in self.rubros else "Sin rubro"

    def insignia(self, letra, tamano=38) -> ft.Container:
        """El cuadradito con la letra del rubro, en su color."""
        e = self.estilos[letra]
        return ft.Container(self.txt(letra, 20, True, color=e["texto"]), width=self.t(tamano),
                            height=self.t(tamano), alignment=ft.Alignment.CENTER, bgcolor=e["base"],
                            border_radius=10, border=ft.Border.all(2, e["texto"]))

    def encabezado(self, letra, cantidad) -> ft.Container:
        """El título de un grupo de productos de un mismo rubro."""
        e = self.estilos.get(letra)
        tinta = e["texto"] if e else None
        return ft.Container(
            ft.Row([self.txt(self.etiqueta(letra), 18, True, color=tinta, expand=True),
                    self.txt(str(cantidad), 18, True, color=tinta)]),
            padding=ft.Padding.symmetric(horizontal=14, vertical=8), border_radius=10,
            bgcolor=e["base"] if e else ft.Colors.OUTLINE_VARIANT)

    def fila(self, titulo, detalles=(), accion=None, elegido=False, rubro="", tono=None,
             extra=()) -> ft.Container:
        """Un renglón grande para tocar.

        Con 'rubro' se pinta con el color de ese rubro y lleva su letra. Con 'tono' (0, 1, 2...)
        los renglones seguidos alternan entre dos tonalidades parecidas, para que se note el avance
        al deslizar. La letra siempre es la que contrasta con el fondo. 'extra': más controles
        debajo (si el renglón es de un rubro, pintalos con tinta(rubro))."""
        estilo = None if elegido else self.estilos.get(rubro)
        impar = (tono or 0) % 2
        if estilo:
            fondo, tinta = estilo["b" if impar else "a"], estilo["texto_fila"]
        else:
            tinta = None
            fondo = (ft.Colors.PRIMARY_CONTAINER if elegido else
                     ft.Colors.SURFACE_CONTAINER_HIGHEST if impar else ft.Colors.SURFACE_CONTAINER_HIGH)
        textos = [self.txt(titulo, 20, True, color=tinta)]
        textos += [self.txt(x, 16, color=tinta) if tinta else self.apagado(x) for x in detalles if x]
        columna = ft.Column([*textos, *extra], spacing=2, tight=True, horizontal_alignment=ESTIRAR)
        contenido = columna
        if estilo:
            contenido = ft.Row([self.insignia(rubro), ft.Container(columna, expand=True)], spacing=12,
                               vertical_alignment=ft.CrossAxisAlignment.CENTER)
        return ft.Container(contenido, padding=14, border_radius=14, ink=accion is not None,
                            bgcolor=fondo, on_click=self.seguro(accion) if accion else None)

    def opciones(self, textos: dict, elegida, al_elegir, tamano=18, alto=11) -> ft.Row:
        """Botones lado a lado donde queda marcado el elegido. textos: {valor: texto}."""
        def una(valor, texto):
            marcada = valor == elegida
            return ft.Container(
                ft.Text(texto, size=self.t(tamano), text_align=ft.TextAlign.CENTER,
                        max_lines=2, weight=ft.FontWeight.BOLD if marcada else None,
                        color=ft.Colors.ON_PRIMARY if marcada else None),
                expand=True, padding=ft.Padding.symmetric(horizontal=2, vertical=alto),
                alignment=ft.Alignment.CENTER, border_radius=12, ink=True,
                bgcolor=ft.Colors.PRIMARY if marcada else ft.Colors.SURFACE_CONTAINER_HIGH,
                on_click=self.seguro(lambda: al_elegir(valor)))
        return ft.Row([una(v, t) for v, t in textos.items()], spacing=6)

    def teclado(self, al_tocar) -> ft.Column:
        """Teclado numérico propio: siempre tiene la coma y nunca tapa nada."""
        def tecla(valor):
            contenido = (ft.Icon(ft.Icons.BACKSPACE_OUTLINED, size=30) if valor == "borrar"
                         else ft.Text(valor, size=28, weight=ft.FontWeight.BOLD))
            return ft.Container(contenido, expand=True, height=56, border_radius=12, ink=True,
                                alignment=ft.Alignment.CENTER,
                                bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                                on_click=self.seguro(lambda: al_tocar(valor)))
        filas = ("7", "8", "9"), ("4", "5", "6"), ("1", "2", "3"), (",", "0", "borrar")
        return ft.Column([ft.Row([tecla(v) for v in f], spacing=6) for f in filas],
                         spacing=6, tight=True)

    # =============================================================== navegación

    def abrir(self, titulo, cuerpo, pie=None, acciones=None, al_volver=None, espacio=10) -> ft.View:
        """Pantalla nueva: 'cuerpo' se desplaza; 'pie' queda fijo abajo."""
        self.contador += 1
        partes = [ft.Column(cuerpo, expand=True, spacing=espacio, scroll=ft.ScrollMode.AUTO,
                            horizontal_alignment=ESTIRAR)]
        if pie:
            partes.append(ft.Column(pie, tight=True, spacing=8, horizontal_alignment=ESTIRAR))
        vista = ft.View(
            route=f"/{self.contador}",
            appbar=ft.AppBar(title=self.txt(titulo, 20, True, max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS), actions=acciones),
            padding=ft.Padding.only(left=12, right=12, bottom=8),
            controls=[ft.SafeArea(ft.Column(partes, expand=True, spacing=8,
                                            horizontal_alignment=ESTIRAR), expand=True)],
            horizontal_alignment=ESTIRAR)
        vista.data = al_volver
        self.page.views.append(vista)
        self.page.update()
        return vista

    def refrescar(self):
        if self.page.views and self.page.views[-1].data:
            self.page.views[-1].data()

    def volver_a(self, cantidad: int):
        """Deja abiertas solo las primeras 'cantidad' pantallas."""
        del self.page.views[max(cantidad, 1):]
        self.refrescar()
        self.page.update()

    def atras(self):
        self.volver_a(len(self.page.views) - 1)

    def al_retroceder(self, e):
        """Botón atrás de Android o flecha de arriba."""
        for i, vista in enumerate(self.page.views):
            if i and vista.route == e.route:
                self.volver_a(i)
                return

    def enfocar(self, campo):
        async def tarea():
            await asyncio.sleep(0.4)  # esperar a que termine el cambio de pantalla
            try:
                await campo.focus()
            except Exception:
                traceback.print_exc()
        self.page.run_task(tarea)

    # =============================================================== carteles

    def confirmado(self, texto):
        """Un cartelito que se va solo: cuenta que se guardó algo sin pedir que toques nada."""
        try:
            self.page.show_dialog(ft.SnackBar(
                content=self.txt(texto, 18, color=ft.Colors.ON_INVERSE_SURFACE),
                duration=5000, show_close_icon=True))
        except Exception:
            traceback.print_exc()

    def ir_al_inicio(self, mensaje=""):
        """Al terminar algo, se vuelve al menú principal (y se cuenta qué pasó)."""
        self.volver_a(1)
        if mensaje:
            self.confirmado(mensaje)

    def avisar(self, titulo, texto):
        self.page.show_dialog(ft.AlertDialog(
            scrollable=True, title=self.txt(titulo, 20, True), content=self.txt(texto),
            actions=[ft.TextButton(content=self.txt("Entendido", 18, True),
                                   on_click=lambda e: self.page.pop_dialog())]))

    def preguntar(self, titulo, texto, si, accion, no="Cancelar"):
        hecho = False

        async def aceptar():
            nonlocal hecho
            if hecho:  # dos toques seguidos no repiten la acción
                return
            hecho = True
            self.page.pop_dialog()
            self.page.update()
            await asyncio.sleep(0.25)
            resultado = accion()
            if inspect.isawaitable(resultado):
                await resultado

        self.page.show_dialog(ft.AlertDialog(
            modal=True, scrollable=True, title=self.txt(titulo, 20, True), content=self.txt(texto),
            actions=[ft.TextButton(content=self.txt(no, 18), on_click=lambda e: self.page.pop_dialog()),
                     ft.TextButton(content=self.txt(si, 18, True), on_click=self.seguro(aceptar))]))

    def pedir_fecha(self, actual: date, al_elegir):
        calendario = ft.DatePicker(first_date=datetime(2020, 1, 1), last_date=datetime.now(),
                                   value=datetime.combine(actual, datetime.min.time()))

        def elegida():
            if calendario.value:
                # Puede llegar como medianoche local pasada a UTC: +12 h evita correr un día.
                al_elegir(min((calendario.value + timedelta(hours=12)).date(), date.today()))

        calendario.on_change = self.seguro(elegida)
        self.page.show_dialog(calendario)

    # =============================================================== inicio

    def ficha_de_rubro(self, letra, marcada, al_tocar) -> ft.Container:
        """Una tecla chica para filtrar por rubro. "?" son los que no tienen rubro."""
        e = self.estilos.get(letra)
        fondo, tinta = (e["base"], e["texto"]) if e else (ft.Colors.SURFACE_CONTAINER_HIGHEST, None)
        ancho = round(46 * min(LETRAS[self.letra][1], 1.15))
        return ft.Container(
            self.txt(letra or "?", 20, True, color=tinta), width=ancho, height=ancho,
            alignment=ft.Alignment.CENTER, bgcolor=fondo, border_radius=12, ink=True,
            border=ft.Border.all(5 if marcada else 1, tinta or ft.Colors.OUTLINE),
            on_click=self.seguro(lambda: al_tocar(letra)))

    def inicio(self):
        self.cargar_rubros()
        buscar = self.campo("Buscar producto", on_change=self.seguro(lambda: pintar()))
        aviso = ft.Column(tight=True, horizontal_alignment=ESTIRAR)
        lista = ft.Column(spacing=8, tight=True, horizontal_alignment=ESTIRAR)
        teclas = ft.Row(wrap=True, spacing=6, run_spacing=6)
        sobre_rubro = ft.Column(tight=True, spacing=8, horizontal_alignment=ESTIRAR)
        filtro = {"rubro": None}  # None: todos. "": sin rubro. Una letra: ese rubro
        modo = {"orden": self.base.ajuste("orden_inicio", "reciente")}
        orden_lista = ft.Column(tight=True, horizontal_alignment=ESTIRAR)

        def renglon(p, orden):
            ultimo = self.base.ultimo_del_producto(p["id"])
            detalle = "Sin precios todavía"
            if ultimo:
                detalle = (f"{d.pesos(ultimo['centavos'])} · {describir(ultimo)}",
                           f"{ultimo['proveedor']} · {fecha_corta(ultimo['fecha'])}"
                           + (" · oferta" if ultimo["tipo"] == "oferta" else ""))
            return self.fila(p["nombre"], detalle if ultimo else [detalle],
                             lambda: self.ficha(p["id"]), rubro=p["categoria"], tono=orden)

        cargar = self.boton("Cargar precios", lambda: self.elegir_proveedor(), True, ft.Icons.ADD)

        importar = self.boton("Recibo con IA", lambda: pantallas_recibo.entrada(self),
                              icono=ft.Icons.RECEIPT_LONG)

        def filtrar(letra):
            filtro["rubro"] = None if filtro["rubro"] == letra else letra
            pintar()

        def ordenar(valor):
            modo["orden"] = valor
            self.base.guardar_ajuste("orden_inicio", valor)
            pintar()

        def pintar():
            texto = d.limpiar(buscar.value)
            rubro = filtro["rubro"]
            cargar.visible = importar.visible = not texto and rubro is None  # los resultados necesitan el lugar
            cuenta = self.base.contar_por_rubro()
            if rubro and rubro not in self.rubros:
                rubro = filtro["rubro"] = None
            teclas.controls = [self.ficha_de_rubro(letra, rubro == letra, filtrar) for letra in self.rubros]
            if cuenta[""]:
                teclas.controls.append(self.ficha_de_rubro("", rubro == "", filtrar))
            teclas.visible = sum(cuenta.values()) > 0
            sobre_rubro.controls = []
            por_rubro = modo["orden"] == "rubro" and rubro is None
            orden_lista.controls = ([self.opciones({"reciente": "Más recientes", "rubro": "Por rubro"},
                                                   modo["orden"], ordenar, 16, 8)]
                                    if teclas.visible and rubro is None else [])
            if rubro is not None:
                cuantos = cuenta[rubro]
                sobre_rubro.controls = [self.encabezado(rubro, cuantos)]
                if rubro == "" and cuantos:
                    sobre_rubro.controls.append(self.boton(
                        "Clasificarlos", lambda: pantallas_datos.clasificar(self), True, ft.Icons.PALETTE))
            productos = self.base.buscar_productos(
                texto, 100 if rubro is not None else 300 if por_rubro else 30, rubro=rubro)
            if por_rubro:  # una sección por rubro, en el orden de las teclas, y al final los sin rubro
                grupos = {}
                for p in productos:
                    grupos.setdefault(p["categoria"] if p["categoria"] in self.rubros else "", []).append(p)
                lista.controls = []
                for letra in [*self.rubros, ""]:
                    if letra in grupos:
                        lista.controls.append(self.encabezado(letra, len(grupos[letra])))
                        lista.controls += [renglon(p, i) for i, p in enumerate(grupos[letra])]
            else:
                lista.controls = [renglon(p, i) for i, p in enumerate(productos)]
            if not productos:
                lista.controls = [self.apagado(
                    "No hay ningún producto con ese nombre." if texto
                    else "No hay productos en este rubro." if rubro is not None
                    else "Todavía no hay nada cargado. Tocá «Cargar precios».", 18)]
            sin_copiar = self.base.precios_sin_copiar()
            tranquilo = not texto and rubro is None  # buscando o filtrando, los resultados necesitan el lugar
            aviso.controls = [self.fila(
                f"Hay {sin_copiar} precios sin copia de seguridad", ["Tocá para guardarla"],
                self.ajustes, elegido=True)] if sin_copiar >= 20 and tranquilo else []
            por_revisar = self.recibos.por_revisar()
            if por_revisar and tranquilo:
                aviso.controls.insert(0, self.fila(
                    "Seguir revisando",
                    [f"{por_revisar} recibo{'s' if por_revisar > 1 else ''} sin terminar"],
                    lambda: pantallas_recibo.anteriores(self), elegido=True))
            self.page.update()

        self.abrir("NegocIA",
                   [self.arriba(buscar), teclas, orden_lista, sobre_rubro, cargar, importar, aviso, lista],
                   acciones=[ft.IconButton(icon=ft.Icons.SETTINGS, icon_size=30,
                                           on_click=self.seguro(self.ajustes))],
                   al_volver=pintar)
        pintar()

    # =============================================================== cargar precios

    def elegir_proveedor(self, producto=None):
        """Paso 1. Si viene 'producto' es porque se cargó desde su ficha."""
        origen = len(self.page.views)
        nombre = self.campo("¿Qué proveedor?", on_change=self.seguro(lambda: pintar()))
        lista = ft.Column(spacing=8, tight=True, horizontal_alignment=ESTIRAR)

        def elegir(id_):
            self.elegir_tipo(self.base.proveedor(id_), producto, origen)

        def pintar():
            texto = d.limpiar(nombre.value)
            proveedores = self.base.buscar_proveedores(texto)
            lista.controls = [self.fila(v["nombre"], accion=lambda v=v: elegir(v["id"]))
                              for v in proveedores]
            if texto and not any(v["busqueda"] == d.normalizar(texto) for v in proveedores):
                lista.controls.append(self.boton(
                    f"Crear «{texto}»", lambda: elegir(self.base.crear_proveedor(texto)), True))
            self.page.update()

        vacio = not self.base.buscar_proveedores()
        nombre.autofocus = vacio
        self.abrir("Proveedor", [self.arriba(nombre), lista], al_volver=pintar)
        pintar()

    def elegir_tipo(self, proveedor, producto, origen):
        """Paso 2: de qué fecha es y si se pagó o es una oferta."""
        carga = {"proveedor": proveedor, "fecha": date.today(), "cargados": 0, "aviso": ""}
        zona = ft.Column(tight=True, spacing=8, horizontal_alignment=ESTIRAR)

        def pintar():
            hoy = date.today()
            elegida = {hoy: "hoy", hoy - timedelta(days=1): "ayer"}.get(carga["fecha"], "otra")
            otra = f"{carga['fecha']:%d/%m}" if elegida == "otra" else "Otra…"
            zona.controls = [self.opciones({"hoy": "Hoy", "ayer": "Ayer", "otra": otra},
                                           elegida, cambiar_fecha)]
            self.page.update()

        def cambiar_fecha(valor):
            if valor != "otra":
                carga["fecha"] = date.today() - timedelta(days=valor == "ayer")
                pintar()
                return
            def puesta(dia):
                carga["fecha"] = dia
                pintar()

            self.pedir_fecha(carga["fecha"], puesta)

        def seguir(tipo):
            carga["tipo"] = tipo
            carga["inicio"] = origen  # pantallas que había antes de elegir proveedor
            if producto:
                carga["volver_a"] = origen
                carga["desde_ficha"] = True  # un solo precio: al guardarlo se vuelve al menú
                self.elegir_presentacion(carga, producto)
            else:
                self.elegir_producto(carga)

        self.abrir(proveedor["nombre"], [
            self.txt("¿De qué fecha es?", 20, True), zona,
            ft.Container(height=8),
            self.txt("¿Qué estás cargando?", 20, True),
            self.boton("Una compra\n(lo que pagué)", lambda: seguir("compra"), True),
            self.boton("Una oferta o lista\n(lo que me ofrecen)", lambda: seguir("oferta")),
        ])
        pintar()

    def elegir_producto(self, carga):
        """Paso 3. Acá se vuelve después de cada precio guardado."""
        nombre = self.campo("¿Qué producto?", autofocus=True,
                            on_change=self.seguro(lambda: pintar()))
        guardado = ft.Column(tight=True, horizontal_alignment=ESTIRAR)
        lista = ft.Column(spacing=8, tight=True, horizontal_alignment=ESTIRAR)
        estado = self.apagado("", 17)

        def pintar():
            texto = d.limpiar(nombre.value)
            productos = self.base.buscar_productos(texto, 6) if texto else []
            lista.controls = [self.fila(p["nombre"], accion=lambda p=p: self.elegir_presentacion(carga, p),
                                        rubro=p["categoria"], tono=i)
                              for i, p in enumerate(productos)]
            if texto and not self.base.producto_con_nombre(texto):
                lista.controls.append(self.boton(f"Crear «{texto}»", lambda: crear(texto), True))
            guardado.controls = ([ft.Row([
                ft.Icon(ft.Icons.CHECK_CIRCLE, size=28, color=ft.Colors.PRIMARY),
                self.txt(carga["aviso"], 17, True, color=ft.Colors.PRIMARY, expand=True)],
                vertical_alignment=ft.CrossAxisAlignment.START)]
                if carga["aviso"] and not texto else [])
            cuantos = carga["cargados"]
            estado.visible = not texto
            estado.value = (f"{carga['proveedor']['nombre']} · {carga['tipo']} · "
                            f"{dia_legible(carga['fecha'])}"
                            + (f" · {cuantos} cargado{'s' if cuantos > 1 else ''}" if cuantos else ""))
            self.page.update()

        def crear(texto):
            self.elegir_presentacion(carga, self.base.producto(self.base.crear_producto(texto)))

        def enter():
            producto = self.base.producto_con_nombre(nombre.value)
            if producto:
                self.elegir_presentacion(carga, producto)

        def al_volver():
            nombre.value = ""
            pintar()
            self.enfocar(nombre)

        nombre.on_submit = self.seguro(enter)
        self.abrir("Cargar", [self.arriba(nombre), guardado, lista, estado],
                   acciones=[ft.TextButton(content=self.txt("Terminar", 18, True),
                                           on_click=self.seguro(lambda: self.volver_a(carga["inicio"])))],
                   al_volver=al_volver)
        carga["volver_a"] = len(self.page.views)
        pintar()

    def elegir_presentacion(self, carga, producto):
        carga["antes_de_presentacion"] = len(self.page.views)
        presentaciones = self.base.presentaciones(producto["id"])
        if not presentaciones:
            self.nueva_presentacion(carga, producto)
        elif len(presentaciones) == 1:
            self.pantalla_precio(carga, producto, presentaciones[0])
        else:
            self.lista_presentaciones(carga, producto)

    def lista_presentaciones(self, carga, producto):
        filas = []
        for p in self.base.presentaciones(producto["id"]):
            ultimo = self.base.referencia(p["id"], carga["proveedor"]["id"], carga["tipo"])
            detalle = f"Último: {d.pesos(ultimo['centavos'])}" if ultimo else "Sin precios"
            filas.append(self.fila(describir(p), [detalle],
                                   lambda p=p: self.pantalla_precio(carga, producto, p)))
        self.abrir("¿Cuál?", [self.txt(producto["nombre"], 22, True), *filas,
                              self.boton("Viene de otra forma",
                                         lambda: self.nueva_presentacion(carga, producto))])

    def nueva_presentacion(self, carga, producto):
        nivel = len(self.page.views)

        def listo(unidades, contenido, unidad):
            id_ = self.base.crear_presentacion(producto["id"], unidades, contenido, unidad)
            del self.page.views[nivel:]  # "atrás" desde el precio no tiene que volver acá
            self.pantalla_precio(carga, producto, self.base.presentacion(id_))

        self.pantalla_presentacion(producto, listo)

    def pantalla_presentacion(self, producto, al_listo, actual=None):
        """Cuántas unidades trae y de qué tamaño, con el teclado propio."""
        e = {"foco": "tamano",
             "unidades": str(actual["unidades"]) if actual and actual["unidades"] > 1 else "",
             "tamano": d.tamano_para_escribir(actual["contenido"], actual["unidad"]) if actual else "",
             "unidad": actual["unidad"] if actual else None}
        cajas = ft.Row(spacing=8)
        medidas = ft.Column(tight=True, horizontal_alignment=ESTIRAR)
        vista_previa = self.txt("", 18, True, text_align=ft.TextAlign.CENTER)

        def caja(clave, titulo, valor):
            marcada = e["foco"] == clave
            return ft.Container(
                ft.Column([self.apagado(titulo, 13), self.txt(valor, 22, True)], spacing=0, tight=True,
                          horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                expand=True, padding=4, border_radius=12, ink=True,
                border=ft.Border.all(3 if marcada else 1,
                                     ft.Colors.PRIMARY if marcada else ft.Colors.OUTLINE),
                on_click=self.seguro(lambda: enfocar_caja(clave)))

        def pintar(error=""):
            cajas.controls = [caja("unidades", "Unidades", e["unidades"] or "1"),
                              caja("tamano", "Tamaño", e["tamano"] or "—")]
            medidas.controls = [self.opciones({"g": "g", "kg": "kg", "ml": "ml", "l": "L"},
                                              e["unidad"], elegir_unidad, 18, 6)]
            if error:
                vista_previa.value, vista_previa.color = error, ft.Colors.ERROR
            else:
                tamano = (f"{e['tamano']} {'L' if e['unidad'] == 'l' else e['unidad'] or '¿?'}"
                          if e["tamano"] else "")
                n = int(e["unidades"] or 1)
                vista_previa.value = (f"{n} × {tamano}" if tamano and n > 1 else
                                      tamano or ("1 unidad" if n == 1 else f"{n} unidades"))
                vista_previa.color = None
            self.page.update()

        def enfocar_caja(clave):
            e["foco"] = clave
            pintar()

        def elegir_unidad(unidad):
            e["unidad"] = None if e["unidad"] == unidad else unidad
            pintar()

        def tocar(tecla):
            if e["foco"] == "unidades":
                e["unidades"] = d.teclear(e["unidades"], tecla, enteros=4, decimales=0).lstrip("0")
            else:
                e["tamano"] = d.teclear(e["tamano"], tecla, enteros=6, decimales=3)
            pintar()

        def listo():
            try:
                unidades = int(e["unidades"] or 1)
                contenido = unidad = None
                if e["tamano"]:
                    contenido = d.contenido_de_texto(e["tamano"], e["unidad"])
                    unidad = e["unidad"]
                elif e["unidad"]:
                    raise d.ErrorDatos("Falta el número del tamaño.")
            except d.ErrorDatos as error:
                pintar(str(error))
                return
            al_listo(unidades, contenido, unidad)

        self.abrir("¿Cómo viene?",
                   [self.txt(producto["nombre"], 19, True),
                    self.apagado("Bulto: poné cuántas unidades trae. Sin tamaño: tocá «Listo».", 15)],
                   pie=[cajas, medidas, vista_previa, self.teclado(tocar),
                        self.boton("Listo", listo, True)])
        pintar()

    def pantalla_precio(self, carga, producto, presentacion):
        e = {"texto": "", "stock": "sin_dato", "guardado": False}
        anterior = self.base.referencia(presentacion["id"], carga["proveedor"]["id"], carga["tipo"])
        visor = self.txt("$ 0", 36, True, text_align=ft.TextAlign.CENTER)
        detalle = self.txt("", 15, text_align=ft.TextAlign.CENTER)
        stock = ft.Column(tight=True, horizontal_alignment=ESTIRAR)
        datos_p = (presentacion["unidades"], presentacion["contenido"], presentacion["unidad"],
                   aprender.de_un_producto(self.base, self.base.producto(producto["id"]))[0])
        que = describir(presentacion)
        bulto = presentacion["unidades"] > 1

        def pintar(error=""):
            visor.value = "$ " + d.miles(e["texto"])
            if error:
                detalle.value, detalle.color = error, ft.Colors.ERROR
            else:
                detalle.color = None
                try:
                    centavos = d.centavos_de_texto(e["texto"])
                except d.ErrorDatos:
                    detalle.value = (f"Precio del bulto entero ({presentacion['unidades']})"
                                     if bulto else f"Precio de {que}")
                else:
                    partes = [d.resumen_unitario(centavos, *datos_p)]
                    if anterior:
                        cambio = d.porcentaje(anterior["centavos"], centavos)
                        partes.append("igual que antes" if centavos == anterior["centavos"]
                                      else f"{'subió' if centavos > anterior['centavos'] else 'bajó'} "
                                           f"{abs(cambio)} %")
                    detalle.value = " · ".join(x for x in partes if x) or f"Precio de {que}"
            stock.controls = [self.opciones({"mucho": "Mucho", "poco": "Poco", "nada": "Nada"},
                                            e["stock"], elegir_stock, 15, 8)]
            self.page.update()

        def elegir_stock(valor):
            e["stock"] = "sin_dato" if e["stock"] == valor else valor
            pintar()

        def tocar(tecla):
            e["texto"] = d.teclear(e["texto"], tecla)
            pintar()

        def guardar(confirmado=False):
            if e["guardado"]:  # dos toques seguidos no cargan dos veces
                return
            try:
                centavos = d.centavos_de_texto(e["texto"])
            except d.ErrorDatos as error:
                pintar(str(error))
                return
            if anterior and not confirmado and d.cambio_grande(anterior["centavos"], centavos):
                self.preguntar(
                    "¿Está bien ese precio?",
                    f"Antes: {d.pesos(anterior['centavos'])} ({anterior['proveedor']}, "
                    f"{fecha_corta(anterior['fecha'])})\nAhora: {d.pesos(centavos)}",
                    "Guardar igual", lambda: guardar(True), no="Corregir")
                return
            self.base.registrar_precio(presentacion["id"], carga["proveedor"]["id"], carga["fecha"],
                                       centavos, carga["tipo"], e["stock"])
            e["guardado"] = True
            carga["cargados"] += 1
            carga["aviso"] = f"Guardado: {producto['nombre']}, {que}: {d.pesos(centavos)}"
            if carga.get("desde_ficha"):
                self.ir_al_inicio(carga["aviso"])
            else:
                self.volver_a(carga["volver_a"])

        arriba = [
            self.txt(producto["nombre"], 18, True, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Container(
                ft.Row([self.txt(que, 19, True, expand=True),
                        ft.Icon(ft.Icons.SWAP_HORIZ, size=28)]),
                padding=ft.Padding.symmetric(horizontal=10, vertical=4), border_radius=10, ink=True,
                bgcolor=ft.Colors.SURFACE_CONTAINER_HIGH,
                on_click=self.seguro(lambda: cambiar_presentacion()))]
        if anterior:
            otro = anterior["proveedor_id"] != carga["proveedor"]["id"]
            arriba.append(self.txt(
                f"Antes: {d.pesos(anterior['centavos'])} · {fecha_corta(anterior['fecha'])}"
                + (" · oferta" if anterior["tipo"] == "oferta" else "")
                + (f" · {anterior['proveedor']}" if otro else ""), 16))
        arriba.append(self.apagado(carga["proveedor"]["nombre"], 14, max_lines=1,
                                   overflow=ft.TextOverflow.ELLIPSIS))

        def cambiar_presentacion():
            del self.page.views[carga["antes_de_presentacion"]:]
            self.lista_presentaciones(carga, producto)

        self.abrir(f"{carga['tipo'].capitalize()} · {dia_legible(carga['fecha'])}", arriba,
                   pie=[ft.Column([visor, detalle], spacing=0, tight=True, horizontal_alignment=ESTIRAR),
                        ft.Row([self.apagado("Hay:", 14), ft.Container(stock, expand=True)], spacing=6),
                        self.teclado(tocar),
                        self.boton("GUARDAR", guardar, True, ft.Icons.CHECK, alto=12)],
                   espacio=4)
        pintar()

    # =============================================================== ficha de producto

    def ficha(self, producto_id):
        cuerpo = ft.Column(spacing=10, tight=True, horizontal_alignment=ESTIRAR)

        def pintar():
            producto = self.base.producto(producto_id)
            historial = self.base.historial(producto_id)
            partes = [self.txt(producto["nombre"], 24, True)]
            extra = " · ".join(x for x in (producto["marca"], producto["observaciones"]) if x)
            if extra:
                partes.append(self.apagado(extra))
            partes.append(self.cartel_rubro(producto["categoria"], lambda: self.elegir_rubro_de(producto)))
            partes.append(self.fila_precio_por(producto))
            partes.append(self.boton("Cargar un precio", lambda: self.elegir_proveedor(producto),
                                     True, ft.Icons.ADD))
            por = aprender.de_un_producto(self.base, producto)[0]
            for p in self.base.presentaciones(producto_id):
                partes.append(self.resumen_presentacion(p, por))
            if historial:
                partes.append(self.txt("Historial", 20, True))
                partes.append(self.apagado("Tocá un renglón para anularlo."))
            partes += [self.renglon_historial(f, pintar, i) for i, f in enumerate(historial)]
            cuerpo.controls = partes
            self.page.update()

        self.abrir("Producto", [cuerpo],
                   acciones=[ft.IconButton(icon=ft.Icons.EDIT, icon_size=30,
                                           on_click=self.seguro(lambda: self.editar_producto(producto_id)))],
                   al_volver=pintar)
        pintar()

    def cartel_rubro(self, letra, accion) -> ft.Container:
        """El rubro del producto, grande y del color de su tecla."""
        e = self.estilos.get(letra)
        return ft.Container(
            ft.Row([self.txt(self.etiqueta(letra) if e else "Sin rubro · tocá para elegir", 19, True,
                             color=e["texto"] if e else None, expand=True),
                    ft.Icon(ft.Icons.EDIT, size=self.t(22), color=e["texto"] if e else None)]),
            padding=ft.Padding.symmetric(horizontal=14, vertical=10), border_radius=12, ink=True,
            bgcolor=e["base"] if e else ft.Colors.SURFACE_CONTAINER_HIGHEST,
            on_click=self.seguro(accion))

    def elegir_rubro_de(self, producto):
        pantallas_datos.elegir_rubro(
            self, producto["categoria"],
            lambda letra: self.base.editar_producto(producto["id"], categoria=letra),
            "Rubro del producto", producto["nombre"])

    def fila_precio_por(self, producto) -> ft.Container:
        """Cómo se compara el precio de este producto, de dónde salió, y para cambiarlo."""
        valor, origen = aprender.de_un_producto(self.base, producto)
        return self.fila(
            "Precio " + aprender.NOMBRES[valor],
            [aprender.explicar(self.base, origen, producto["nombre"], producto["categoria"]),
             "Tocá para cambiarlo"],
            lambda: pantallas_datos.elegir_precio_por(
                self, producto["precio_por"],
                lambda v: self.base.editar_producto(producto["id"], precio_por=v),
                "Cómo comparar", producto["nombre"], permitir_dejar=True))

    def resumen_presentacion(self, p, por) -> ft.Container:
        columna = [self.txt(describir(p), 20, True)]
        compra = self.base.ultima_compra(p["id"])
        if compra:
            unitario = d.resumen_unitario(compra["centavos"], p["unidades"], p["contenido"], p["unidad"],
                                          por)
            columna += [self.apagado("Última compra"),
                        self.txt(d.pesos(compra["centavos"]), 30, True, color=ft.Colors.PRIMARY),
                        self.txt(f"{compra['proveedor']} · {fecha_corta(compra['fecha'])}", 17)]
            if unitario:
                columna.append(self.apagado(unitario))
        else:
            columna.append(self.apagado("Sin compras todavía"))
        vigentes = self.base.por_proveedor(p["id"])
        if vigentes:
            columna.append(ft.Divider())
            columna.append(self.apagado("Último precio de cada proveedor, del más barato:"))
        for f in vigentes:
            notas = " · ".join(x for x in (f["tipo"], fecha_corta(f["fecha"]),
                                           STOCK[f["disponibilidad"]], antiguedad(f["fecha"])) if x)
            columna.append(ft.Column([self.txt(f"{d.pesos(f['centavos'])}  {f['proveedor']}", 19, True),
                                      self.apagado(notas)], spacing=0, tight=True))
        return ft.Container(ft.Column(columna, spacing=4, tight=True, horizontal_alignment=ESTIRAR),
                            padding=14, border_radius=14, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGH)

    def renglon_historial(self, f, al_anular, orden=0) -> ft.Container:
        anulado = bool(f["anulado_en"])
        texto = f"{fecha_corta(f['fecha'])}  {d.pesos(f['centavos'])}"
        detalle = f"{f['proveedor']} · {describir(f)} · {f['tipo']}"

        def anular():
            self.base.anular_precio(f["id"])
            al_anular()

        accion = None if anulado else lambda: self.preguntar(
            "¿Anular este precio?",
            f"{texto}\n{detalle}\n\nDeja de contar, pero queda anotado en el historial.",
            "Anular", anular)
        fila = self.fila(("ANULADO  " if anulado else "") + texto, [detalle], accion, tono=orden)
        fila.opacity = 0.5 if anulado else 1
        return fila

    # =============================================================== editar

    def editar_campo(self, titulo, valor, guardar, **otros):
        """Un solo campo por pantalla, arriba de todo."""
        campo = self.campo(titulo, valor, autofocus=True, **otros)

        hecho = False

        def aceptar():
            nonlocal hecho
            if hecho:
                return
            guardar(campo.value or "")
            hecho = True
            self.atras()

        campo.on_submit = self.seguro(aceptar)
        self.abrir(titulo, [self.arriba(campo), self.boton("Guardar", aceptar, True)])

    def editar_producto(self, producto_id):
        cuerpo = ft.Column(spacing=8, tight=True, horizontal_alignment=ESTIRAR)

        def renglon(titulo, clave, producto):
            return self.fila(titulo, [producto[clave] or "(vacío)"], lambda: self.editar_campo(
                titulo, producto[clave],
                lambda v: self.base.editar_producto(producto_id, **{clave: v})))

        def presentacion(p):
            def guardar(unidades, contenido, unidad):
                def aplicar():
                    self.base.editar_presentacion(p["id"], unidades, contenido, unidad)
                    self.atras()
                if (unidades, contenido, unidad) == (p["unidades"], p["contenido"], p["unidad"]):
                    self.atras()
                    return
                cuantos = self.base.cantidad_de_precios(p["id"])
                if cuantos:
                    self.preguntar(
                        "¿Cambiar la presentación?",
                        f"Tiene {cuantos} precio(s) cargados. Sirve para corregir un error: esos "
                        "precios pasan a ser de la presentación nueva.\n\nSi el producto ahora "
                        "viene distinto, cancelá y cargalo como otra presentación.",
                        "Cambiar", aplicar)
                else:
                    aplicar()

            return self.fila(describir(p), ["Tocá para corregir"], lambda: self.pantalla_presentacion(
                self.base.producto(producto_id), guardar, actual=p))

        def ocultar():
            def hacer():
                nombre = self.base.producto(producto_id)["nombre"]
                self.base.editar_producto(producto_id, activo=0)
                self.ir_al_inicio(f"Se ocultó «{nombre}».")
            self.preguntar("¿Ocultar el producto?",
                           "No se borra nada. Si más adelante creás uno con el mismo nombre, vuelve.",
                           "Ocultar", hacer)

        def pintar():
            producto = self.base.producto(producto_id)
            cuerpo.controls = [renglon("Nombre", "nombre", producto),
                               renglon("Marca", "marca", producto),
                               renglon("Observaciones", "observaciones", producto),
                               self.fila("Rubro", [self.etiqueta(producto["categoria"])],
                                         lambda: self.elegir_rubro_de(producto),
                                         rubro=producto["categoria"]),
                               self.fila_precio_por(producto),
                               self.txt("Presentaciones", 20, True),
                               *[presentacion(p) for p in self.base.presentaciones(producto_id)],
                               ft.Container(height=12),
                               self.boton("Ocultar este producto", ocultar)]
            self.page.update()

        self.abrir("Editar", [cuerpo], al_volver=pintar)
        pintar()

    def proveedores(self):
        cuerpo = ft.Column(spacing=8, tight=True, horizontal_alignment=ESTIRAR)

        def pintar():
            lista = self.base.buscar_proveedores()
            cuerpo.controls = [self.fila(v["nombre"], [v["telefono"], v["observaciones"]],
                                         lambda v=v: self.editar_proveedor(v["id"]), tono=i)
                               for i, v in enumerate(lista)]
            if not lista:
                cuerpo.controls = [self.apagado("Se crean solos al cargar precios.", 18)]
            self.page.update()

        self.abrir("Proveedores", [cuerpo], al_volver=pintar)
        pintar()

    def editar_proveedor(self, proveedor_id):
        cuerpo = ft.Column(spacing=8, tight=True, horizontal_alignment=ESTIRAR)

        def renglon(titulo, clave, proveedor, **otros):
            return self.fila(titulo, [proveedor[clave] or "(vacío)"], lambda: self.editar_campo(
                titulo, proveedor[clave],
                lambda v: self.base.editar_proveedor(proveedor_id, **{clave: v}), **otros))

        def pintar():
            v = self.base.proveedor(proveedor_id)
            cuerpo.controls = [renglon("Nombre", "nombre", v),
                               renglon("Teléfono", "telefono", v, keyboard_type=ft.KeyboardType.PHONE),
                               renglon("Observaciones", "observaciones", v)]
            self.page.update()

        self.abrir("Proveedor", [cuerpo], al_volver=pintar)
        pintar()

    # =============================================================== ajustes y copias

    def ajustes(self):
        cuerpo = ft.Column(spacing=10, tight=True, horizontal_alignment=ESTIRAR)

        def cambiar_letra(valor):
            self.letra = valor
            self.base.guardar_ajuste("letra", valor)
            self.reiniciar()
            self.ajustes()

        def pintar():
            totales = self.base.totales()
            ultima = self.base.ajuste("ultima_copia")
            ultima = (datetime.fromisoformat(ultima).astimezone().strftime("%d/%m/%Y %H:%M")
                      if ultima else "nunca")
            cuerpo.controls = [
                self.txt("Tamaño de letra", 20, True),
                self.opciones({k: v[0] for k, v in LETRAS.items()}, self.letra, cambiar_letra, 16),
                self.boton("Proveedores", self.proveedores, icono=ft.Icons.LOCAL_SHIPPING),
                self.boton("Rubros y colores", lambda: pantallas_datos.rubros(self),
                           icono=ft.Icons.PALETTE),
                ft.Divider(),
                self.txt("Copia de seguridad", 20, True),
                self.apagado(f"Productos: {totales['productos']} · Precios: {totales['precios']}\n"
                             f"Última copia: {ultima}"),
                self.boton("Guardar copia", self.guardar_copia, True, ft.Icons.SAVE_ALT),
                self.apagado("Guardala fuera del teléfono (Drive, la compu…)."),
                self.boton("Restaurar una copia", self.restaurar, icono=ft.Icons.RESTORE),
            ]
            if self.base.hay_restauracion_para_deshacer():
                cuerpo.controls.append(self.boton("Deshacer la última restauración", self.deshacer))
            cuerpo.controls += [
                ft.Divider(),
                self.txt("Datos en JSON", 20, True),
                self.apagado("Para que una IA te ayude a ordenar los datos (por ejemplo, ponerle rubro "
                             "a los productos) y volver a cargar lo que devuelve."),
                self.boton("Exportar e importar", lambda: pantallas_datos.pantalla_json(self),
                           icono=ft.Icons.DATA_OBJECT)]
            cuerpo.controls += [ft.Divider(), self.apagado(f"NegocIA {VERSION} (alpha)")]
            self.page.update()

        self.abrir("Ajustes", [cuerpo], al_volver=pintar)
        pintar()

    async def guardar_copia(self):
        contenido = self.base.copia()
        ruta = await ft.FilePicker().save_file(
            dialog_title="Guardar copia de NegocIA",
            file_name=f"negocia-copia-{datetime.now():%Y-%m-%d-%H%M}.db", src_bytes=contenido)
        if ruta or self.page.web:
            self.base.copia_hecha()
            self.refrescar()
            self.avisar("Copia guardada", "Fijate que el archivo esté donde lo elegiste.")
        else:
            self.avisar("No se guardó", "Se canceló antes de elegir dónde guardarla.")

    async def restaurar(self):
        archivos = await ft.FilePicker().pick_files(
            dialog_title="Elegí la copia", allow_multiple=False, with_data=True)
        if not archivos:
            return
        contenido = archivos[0].bytes
        if contenido is None and archivos[0].path:
            with open(archivos[0].path, "rb") as archivo:
                contenido = archivo.read()
        info = self.base.revisar_copia(contenido)
        actual = self.base.totales()

        def hacer():
            self.base.restaurar(contenido)
            self.reiniciar()
            self.avisar("Listo", "Se restauró la copia.")

        ultima = f", el último del {fecha_corta(info['ultima_fecha'])}" if info["ultima_fecha"] else ""
        self.preguntar(
            "¿Reemplazar los datos?",
            f"La copia tiene — productos: {info['productos']}, precios: {info['precios']}{ultima}.\n\n"
            f"Se reemplaza lo de ahora — productos: {actual['productos']}, "
            f"precios: {actual['precios']}.",
            "Reemplazar", hacer)

    def deshacer(self):
        def hacer():
            self.base.deshacer_restauracion()
            self.reiniciar()
            self.avisar("Listo", "Volvieron los datos de antes.")
        self.preguntar("¿Deshacer la restauración?",
                       "Vuelven los datos que había antes. Lo cargado después de restaurar se pierde.",
                       "Deshacer", hacer)

    def reiniciar(self):
        """Vuelve a armar todo desde el inicio (cambió la letra o los datos)."""
        letra = self.base.ajuste("letra", self.letra)
        self.letra = letra if letra in LETRAS else "grande"
        self.cargar_rubros()
        self.page.views.clear()
        self.inicio()


def main(page: ft.Page):
    page.title = "NegocIA"
    page.theme = ft.Theme(color_scheme_seed=ft.Colors.TEAL)
    page.dark_theme = ft.Theme(color_scheme_seed=ft.Colors.TEAL)
    espanol = ft.Locale("es", "AR")
    page.locale_configuration = ft.LocaleConfiguration(supported_locales=[espanol],
                                                       current_locale=espanol)
    try:
        app = App(page, d.Base(os.path.join(carpeta_datos(), "negocia.db")))
        page.on_view_pop = app.al_retroceder
        app.reiniciar()
    except Exception as error:
        traceback.print_exc()
        page.add(ft.SafeArea(ft.Text(
            f"NegocIA no pudo abrir los datos.\n\n{error}\n\n"
            "No desinstales la app (se perderían). Sacale una captura a esto.", size=20)))


if __name__ == "__main__":
    ft.run(main)
