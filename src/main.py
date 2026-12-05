"""Ejemplo para aprender Flet (probado con Flet 1.1.4). No es NegocIA todavía."""

import os
import re
import sqlite3
from contextlib import closing
from decimal import Decimal

import flet as ft

# En una app empaquetada, Flet indica dónde guardar datos; si no, se usa esta carpeta
BASE = os.path.join(os.getenv("FLET_APP_STORAGE_DATA", "."), "practica.db")


def consultar(sql, datos=()):
    # Abre la base, ejecuta, confirma los cambios y cierra
    with closing(sqlite3.connect(BASE)) as con, con:
        return con.execute(sql, datos).fetchall()


def main(page: ft.Page):
    page.title = "Práctica de precios"
    page.scroll = ft.ScrollMode.AUTO

    consultar(
        "CREATE TABLE IF NOT EXISTS precio "
        "(id INTEGER PRIMARY KEY, producto TEXT, centavos INTEGER)"
    )

    producto = ft.TextField(label="Producto")
    precio = ft.TextField(label="Precio (ej: 1500,50)", keyboard_type=ft.KeyboardType.NUMBER)
    aviso = ft.Text()
    lista = ft.Column()

    def mostrar():
        filas = consultar("SELECT producto, centavos FROM precio ORDER BY id DESC")
        lista.controls = [ft.Text(f"{p}: $ {c // 100},{c % 100:02d}") for p, c in filas]

    async def guardar(e):
        nombre = (producto.value or "").strip()
        texto = (precio.value or "").strip()
        # Solo números, con hasta dos decimales y sin separador de miles
        if not nombre or not re.fullmatch(r"\d+([.,]\d{1,2})?", texto):
            aviso.value = "Revisá el producto y el precio (sin separador de miles)"
            return
        # El dinero se guarda en centavos (entero) para no tener errores de redondeo
        centavos = int(Decimal(texto.replace(",", ".")) * 100)
        consultar("INSERT INTO precio (producto, centavos) VALUES (?, ?)", (nombre, centavos))
        producto.value = ""
        precio.value = ""
        aviso.value = "Guardado"
        mostrar()
        # El cursor vuelve arriba, listo para el próximo producto
        await producto.focus()

    async def ir_a_precio(e):
        await precio.focus()

    # La tecla Enter del teclado pasa al precio y, desde el precio, guarda
    producto.on_submit = ir_a_precio
    precio.on_submit = guardar

    mostrar()
    page.add(
        ft.SafeArea(
            content=ft.Column([producto, precio, ft.Button("Guardar", on_click=guardar), aviso, lista])
        )
    )


if __name__ == "__main__":
    ft.run(main)
