# POS Product Presentations | Odoo 18

Este módulo permite vender un producto por unidad, paquete, docena o caja sin
cambiar su unidad de inventario. Cada presentación se configura por variante con
su propio nombre, equivalencia y precio.

- **Versión:** 18.0.6.12.0
- **Licencia:** LGPL-3
- **Autor:** Velatek

## Requisitos e instalación

- Odoo 18.
- Módulos de Odoo `point_of_sale`, `product`, `sale`, `stock`, `uom` y `base_setup`.
- Biblioteca Python `openpyxl` para importar y generar archivos Excel.

1. Copie `pos_product_presentations_v18` dentro de una ruta de addons de Odoo.
2. Instale la dependencia con `pip install openpyxl` si no está disponible.
3. Reinicie Odoo y actualice la lista de aplicaciones.
4. Instale **POS Product Presentations**.
5. Cierre y vuelva a abrir las sesiones POS para cargar el catálogo.

## Unidades de medida y tipos de paquete

Al instalar el módulo aparecen 94 unidades nuevas en las categorías nativas
**Peso**, **Unidad** y **Volumen**. Las conversiones agregadas usan 0.45359237 kg
por libra y 3.785411784 L por galón estadounidense. El quintal de este catálogo
equivale a 100 lb. Las unidades nativas se conservan con sus factores de Odoo.

Los 22 nombres genéricos de empaque aparecen en **Tipos de paquete** de
Inventario. El producto conserva su unidad de inventario y cada presentación POS
se configura por separado en la ficha del producto.

Al desinstalar, Odoo elimina los registros del catálogo creados por el módulo.
Las unidades con referencias que impiden su eliminación quedan archivadas.

## Funcionamiento

Cada presentación define un nivel de precio. Por ejemplo, si **Blíster** equivale
a 1 unidad y cuesta $2, **Caja** equivale a 4 y cuesta $6, y **Fardo** equivale a
12 y cuesta $15, los rangos quedan así:

- Blíster: de 1 a 3 unidades a $2 por unidad.
- Caja: de 4 a 11 unidades a `$6 ÷ 4 = $1.50` por unidad.
- Fardo: desde 12 unidades, sin límite, a `$15 ÷ 12 = $1.25` por unidad.

Una caja más 3 unidades se vende como 7 unidades a $1.50, para un total de
$10.50, y se muestra como `1 Caja + 3 unidades`. Si se eligen 36 unidades al
precio de fardo, se muestra como `3 Fardos`.

Odoo recibe las unidades físicas en la línea y por eso inventario, devoluciones,
facturación, pagos y sincronización continúan usando el flujo estándar. Además,
la línea conserva una fotografía del nombre, cantidad comercial, equivalencia y
precio usados en la venta.

## Configuración

1. Abra **Punto de venta → Productos → Productos**.
2. Abra el producto y entre en **Presentaciones POS**.
3. Agregue libremente las presentaciones necesarias. No existen plantillas ni
   cantidades fijas en el código.
4. Indique nombre, equivalencia entera o decimal y el precio final con IVA. El módulo calcula
   automáticamente el precio sin IVA con ocho decimales para evitar diferencias de centavos.
5. En productos con variantes, abra cada variante y configure sus propias
   presentaciones.
6. Cierre y vuelva a abrir la sesión del POS para actualizar el catálogo local.

Solo un gerente de Punto de Venta puede crear o modificar presentaciones. Un
cajero puede utilizarlas, pero no cambiar su configuración desde la caja.

## Importación masiva desde Excel

1. Abra **Punto de venta → Productos → Importar presentaciones**. La opción se
   encuentra debajo de **Opciones de combinaciones**.
2. Confirme la **Compañía** y pulse **Descargar plantilla Excel**. El asistente
   propone la compañía activa. Si solo tiene acceso a una, el campo queda fijo.
3. El archivo incluye productos de la compañía seleccionada y productos compartidos.
   La columna **Compañía** se llena con la selección del asistente.
4. Complete las columnas de presentación únicamente para los productos que
   necesite. Las filas sin información de presentación se ignoran.
5. Escriba el **Precio final con IVA** antes del descuento. En **Descuento (%)**
   escriba, por ejemplo, `5%`, o deje la celda vacía para aplicar 0 %. La plantilla
   calcula el precio con descuento con y sin IVA. Las mismas opciones están
   disponibles al editar la presentación en la ficha del producto.
6. Duplique la fila de un producto si necesita cargarle varias presentaciones.
7. No cambie los encabezados.
8. Cargue el archivo `.xlsx` y pulse **Importar** con la misma compañía seleccionada.
   Si la columna **Compañía** está vacía, se usa la selección del asistente. Las
   filas que indiquen una compañía diferente se rechazan.
9. Revise el resumen de presentaciones creadas, actualizadas y rechazadas.

La primera columna siempre es **Nombre del producto**. La coincidencia ignora
mayúsculas y espacios sobrantes. Si existen varios productos con el mismo nombre,
debe completar **Referencia interna** para evitar asignaciones ambiguas.

La plantilla incluye **Descuento (%)** y **Precio con descuento e IVA**.
Odoo vuelve a calcular los precios al importar. Si se importa nuevamente la misma
presentación para el mismo producto y compañía, se actualiza el registro.
Las plantillas anteriores conservan el descuento ya guardado al actualizar una
presentación.

## Uso por el cajero

1. Pulse un producto en el catálogo.
2. Si no tiene presentaciones, se añade normalmente.
3. Si tiene presentaciones activas, aparece un selector con sus opciones.
4. Seleccione el nivel de precio. Cada opción muestra el precio total y el precio por unidad.
5. Indique cuántas unidades adicionales llevará. El selector limita automáticamente
   la cantidad antes del siguiente nivel; la presentación mayor no tiene límite.
6. Revise la composición, unidades físicas y total y pulse **Agregar al pedido**.
7. Si cancela, no se agrega ninguna línea.

La línea y el ticket muestran, por ejemplo, `1 × Caja + 3 unidades extra, todas
a $1.50 c/u`. Si el
cajero modifica manualmente cantidad o precio, se elimina esa descripción para
no conservar información inconsistente.

En pantalla se muestra la cantidad y el precio comerciales (`1 Caja × $13`),
aunque internamente la línea conserve las unidades base (`6 × $2.1667`) para que
el inventario descuente correctamente. Si otro módulo impide asignar las unidades
por falta de existencias, la presentación no se agrega y se muestra una
advertencia; nunca se deja una línea parcial con el precio dividido.

## Códigos de barras y etiquetas

En **Presentaciones POS**, escriba o escanee un código de barras para la
presentación, o pulse **Generar** para crear un EAN-13. Use **Imprimir** para
elegir el diseño de la etiqueta. Al escanear el código en el POS, se identifica
la presentación comercial correspondiente.

## Restricción de stock en Punto de Venta

En **Ajustes generales → Punto de Venta**, active **Restringir ventas por stock
mínimo** e indique el mínimo para la compañía. Con un mínimo de 3 y 8 unidades
disponibles, se permite vender 5 y se bloquea vender 6.

La comprobación usa la ubicación de origen de la caja y la unidad de inventario
de cada producto rastreado. Suma las cantidades del pedido, incluidas las
equivalencias de las presentaciones, y vuelve a verificar al validar el pago.
La comprobación requiere conexión a Odoo cuando la opción está activa. Después
de cambiar el ajuste, recargue el POS.

El **Semáforo de existencias** muestra el estado del stock en la ficha y en las
vistas de lista y kanban de productos. Se pueden configurar umbrales por producto.

## Uso en presupuestos y pedidos de venta

La misma lógica de niveles está disponible en las líneas de **Ventas** para los
productos con presentaciones activas configuradas para la compañía del pedido:

1. Agregue el producto al presupuesto o pedido.
2. El sistema selecciona inicialmente la presentación de menor equivalencia.
3. Elija otra presentación si corresponde e indique las unidades adicionales.
4. La cantidad física, el precio sin IVA por unidad y los impuestos se recalculan
   automáticamente. La pantalla también muestra el precio final por unidad.
5. Cada nivel se limita una unidad antes de la siguiente presentación; la mayor
   no tiene límite. Por ejemplo, 36 unidades en un fardo de 12 se muestran como
   `3 × Fardo`.

La cantidad y el precio quedan protegidos mientras exista una presentación en la
línea, evitando que una edición manual deje el pedido con valores inconsistentes.

## Reglas y alcance

- Presentaciones dinámicas por variante y compañía.
- Equivalencia entera o decimal mayor que cero y precio no negativo.
- Las líneas con diferentes presentaciones no se fusionan.
- Pesables, combos y productos con lote o serie conservan su flujo nativo.
- Los cambios del catálogo no alteran pedidos anteriores.
- La plantilla y la importación calculan el precio base con IVA fijo del 13 %.
  Odoo aplica el impuesto configurado en cada operación.
- El catálogo se precarga y funciona sin conexión; los cambios requieren reabrir
  la sesión.

## Pruebas recomendadas

- Productos sin presentación y con varias presentaciones.
- Cancelación y cantidades cero, negativas o decimales.
- Tres cajas de 24 a $48: 72 unidades y subtotal esperado de $144.
- Operación sin conexión y sincronización posterior.
- Cambio de configuración sin alterar pedidos históricos.
- Presentaciones distintas del mismo producto en líneas separadas.
- Devoluciones, inventario, impuestos, descuentos, factura y DTE.
- Variantes y control multicompañía.

## Pruebas automatizadas

Ejecute el siguiente comando sobre una base de pruebas.

    odoo-bin -d BASE_TEST -i pos_product_presentations_v18 --test-enable \
      --stop-after-init --addons-path=addons,custom_addons

Cubren equivalencias, valores inválidos, consistencia de la fotografía y
cantidades negativas utilizadas en devoluciones.

## Estructura

- `models/`: presentaciones, productos e integración con líneas de POS y Ventas.
- `wizards/`: importación masiva desde Excel y selección del diseño de etiquetas.
- `report/`: etiquetas de códigos de barras.
- `data/`: catálogo de unidades de medida y tipos de paquete.
- `static/src/`: selector OWL e integración con la pantalla del cajero.
- `views/`: configuración de presentaciones en productos.
- `security/`: permisos y aislamiento multicompañía.
- `tests/`: pruebas automatizadas de validación, importación y trazabilidad.
