import base64
import io
import math
import re
import unicodedata

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from odoo import _, fields, models
from odoo.exceptions import UserError, ValidationError


HEADERS = [
    "Nombre del producto",
    "Referencia interna",
    "Nombre de presentación",
    "Equivalencia",
    "Precio final con IVA",
    "Precio sin IVA (calculado)",
    "Activo",
    "Secuencia",
    "Compañía",
]
DISCOUNT_HEADER = "Descuento (%)"
DISCOUNTED_PRICE_HEADER = "Precio con descuento e IVA"

class PosPresentationImportWizard(models.TransientModel):
    _name = "pos.presentation.import.wizard"
    _description = "Importar presentaciones POS desde Excel"

    company_id = fields.Many2one(
        "res.company", string="Compañía", required=True, default=lambda self: self.env.company,
    )
    allowed_company_ids = fields.Many2many("res.company", compute="_compute_allowed_companies")
    single_company = fields.Boolean(compute="_compute_allowed_companies")
    file = fields.Binary(string="Archivo Excel", attachment=False)
    filename = fields.Char(string="Nombre del archivo")
    result = fields.Text(string="Resultado", readonly=True)
    template_file = fields.Binary(readonly=True, attachment=False)
    template_filename = fields.Char(readonly=True)

    @staticmethod
    def _normalized(value):
        value = unicodedata.normalize("NFKD", str(value or ""))
        value = "".join(character for character in value if not unicodedata.combining(character))
        return " ".join(value.split()).casefold()

    @classmethod
    def _product_code(cls, value):
        """Extract the commercial code embedded in names such as 'Base BS-10'."""
        normalized = cls._normalized(value).upper()
        matches = re.findall(r"(?<![A-Z0-9])([A-Z]{1,12}-\d+[A-Z0-9]*)(?![A-Z0-9])", normalized)
        return matches[-1] if matches else ""

    @staticmethod
    def _clean_text(value):
        return " ".join(str(value or "").split())

    @staticmethod
    def _integer(value, label, default=None):
        if value in (None, "") and default is not None:
            return default
        if isinstance(value, bool):
            raise ValidationError(_("%s debe ser un número entero.", label))
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValidationError(_("%(label)s debe ser un número entero; se recibió '%(value)s'.",
                                    label=label, value=value or "vacío"))
        if not math.isfinite(number) or not number.is_integer():
            raise ValidationError(_("%(label)s debe ser un número entero; se recibió '%(value)s'.",
                                    label=label, value=value))
        return int(number)

    @staticmethod
    def _price(value):
        try:
            price = float(value)
        except (TypeError, ValueError):
            raise ValidationError(_("El precio debe ser numérico."))
        if not math.isfinite(price) or price < 0:
            raise ValidationError(_("El precio no puede ser negativo."))
        return price

    @classmethod
    def _boolean(cls, value):
        if value in (None, ""):
            return True
        if isinstance(value, bool):
            return value
        normalized = cls._normalized(value)
        if normalized in {"si", "sí", "s", "yes", "true", "1", "activo"}:
            return True
        if normalized in {"no", "n", "false", "0", "inactivo"}:
            return False
        raise ValidationError(_("Activo debe contener Sí o No."))

    def _compute_allowed_companies(self):
        for wizard in self:
            wizard.allowed_company_ids = wizard.env.user.company_ids
            wizard.single_company = len(wizard.allowed_company_ids) == 1

    def _for_selected_company(self):
        self.ensure_one()
        if self.company_id not in self.env.user.company_ids:
            raise UserError(_("Seleccione una compañía autorizada."))
        return self.with_context(allowed_company_ids=self.company_id.ids)

    def _company_products(self):
        return self.env["product.product"].search([
            ("company_id", "in", [False, self.company_id.id]),
        ])

    def _template_products(self):
        products = self._company_products()
        return products.sorted(
            key=lambda product: (
                self._normalized(product.display_name),
                self._normalized(product.default_code),
                product.id,
            )
        )

    def _build_template(self):
        self.ensure_one()
        workbook = Workbook()
        workbook.calculation.fullCalcOnLoad = True
        workbook.calculation.forceFullCalc = True
        workbook.calculation.calcMode = "auto"
        sheet = workbook.active
        sheet.title = "Presentaciones"
        sheet.append([*HEADERS, DISCOUNT_HEADER, DISCOUNTED_PRICE_HEADER])
        header_fill = PatternFill("solid", fgColor="714B67")
        for cell in sheet[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")
        widths = [34, 20, 28, 16, 22, 24, 12, 12, 26, 18, 28]
        for index, width in enumerate(widths, 1):
            sheet.column_dimensions[chr(64 + index)].width = width
        sheet.freeze_panes = "A2"
        sheet["A1"].comment = Comment(
            "Nombre exacto del producto. Se ignoran mayúsculas y espacios sobrantes.",
            "Velatek",
        )
        sheet["B1"].comment = Comment(
            "Opcional. Úsela cuando existan dos productos con el mismo nombre.",
            "Velatek",
        )
        sheet["D1"].comment = Comment(
            "Cantidad de unidades base que contiene la presentación. Ej.: Caja = 4.",
            "Velatek",
        )
        sheet["E1"].comment = Comment(
            "Escriba el precio de la presentación con IVA antes del descuento.",
            "Velatek",
        )
        sheet["F1"].comment = Comment(
            "Precio con descuento y sin IVA, calculado con ocho decimales.",
            "Velatek",
        )
        input_fill = PatternFill("solid", fgColor="FFF2CC")
        calculated_fill = PatternFill("solid", fgColor="E7E6E6")
        active_validation = DataValidation(type="list", formula1='"Sí,No"')
        sheet.add_data_validation(active_validation)
        active_validation.add("G2:G10000")
        discount_validation = DataValidation(
            type="decimal", operator="between", formula1=0, formula2=1,
            allow_blank=True, showErrorMessage=True,
            errorTitle="Descuento inválido", error="Escriba un porcentaje entre 0 % y 100 %.",
        )
        sheet.add_data_validation(discount_validation)
        discount_validation.add("J2:J10001")
        for product in self._template_products():
            row_number = sheet.max_row + 1
            sheet.append([
                product.name,
                product.default_code or "",
                "",
                "",
                "",
                f'=IF(OR(E{row_number}="",D{row_number}=""),"",ROUND(K{row_number}/1.13,8))',
                "Sí",
                10,
                self.company_id.name,
                0,
                f'=IF(E{row_number}="","",ROUND(E{row_number}*(1-ROUND(J{row_number}*100,2)/100),2))',
            ])
            sheet.cell(row_number, 5).number_format = '$#,##0.00'
            sheet.cell(row_number, 6).number_format = '$#,##0.00000000'
            sheet.cell(row_number, 5).fill = input_fill
            sheet.cell(row_number, 6).fill = calculated_fill

            sheet.cell(row_number, 10).number_format = '0.00%'
            sheet.cell(row_number, 10).fill = input_fill
            sheet.cell(row_number, 11).number_format = '$#,##0.00'
            sheet.cell(row_number, 11).fill = calculated_fill
        sheet.auto_filter.ref = f"A1:K{sheet.max_row}"

        instructions = workbook.create_sheet("Instrucciones")
        instructions.append(["Campo", "Regla"])
        instructions_rows = [
            ("MÉTODO DE PRECIOS", "Ingrese el precio con IVA antes del descuento y, si aplica, el descuento."),
            ("Ejemplo Caja", "Equivalencia 4 y precio final $6.00. Excel calcula $5.30973451 sin IVA."),
            ("Resultado en POS", "Caja + 2 unidades: 6 unidades × $1.50 = $9.00 final."),
            ("Nombre del producto", "Se precarga con productos de la compañía seleccionada y productos compartidos."),
            ("Referencia interna", "Opcional. Recomendable si hay nombres duplicados."),
            ("Nombre de presentación", "Obligatorio. Ej.: Caja, Docena o Paquete."),
            ("Equivalencia", "Cantidad mayor que cero. Admite enteros y decimales."),
            ("Precio final con IVA", "Precio de la presentación con IVA antes del descuento."),
            ("Precio sin IVA (calculado)", "NO EDITAR. Precio con descuento ÷ 1.13, con 8 decimales."),
            ("Activo", "Sí o No. Si queda vacío se considera Sí."),
            ("Secuencia", "Entero opcional; si queda vacío se usa 10."),
            ("Compañía", "Debe coincidir con la compañía seleccionada en Odoo."),
            (DISCOUNT_HEADER, "Opcional. Escriba 5% para aplicar cinco por ciento. Vacío equivale a 0%."),
            (DISCOUNTED_PRICE_HEADER, "Se calcula automáticamente a partir del precio y el descuento."),
        ]
        for row in instructions_rows:
            instructions.append(row)
        for cell in instructions[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = header_fill
        instructions.column_dimensions["A"].width = 28
        instructions.column_dimensions["B"].width = 85
        instructions.freeze_panes = "A2"
        output = io.BytesIO()
        workbook.save(output)
        return output.getvalue()

    def action_download_template(self):
        self = self._for_selected_company()
        self.write({
            "template_file": base64.b64encode(self._build_template()),
            "template_filename": "plantilla_presentaciones_pos.xlsx",
        })
        return {
            "type": "ir.actions.act_url",
            "url": (
                "/web/content/?model=pos.presentation.import.wizard"
                f"&id={self.id}&field=template_file&filename_field=template_filename&download=true"
            ),
            "target": "self",
        }

    def _product_indexes(self):
        products = self._company_products()
        by_name = {}
        by_reference = {}
        by_code = {}
        for product in products:
            names = {self._normalized(product.name), self._normalized(product.display_name)}
            for name in names - {""}:
                by_name.setdefault(name, self.env["product.product"])
                by_name[name] |= product
                code = self._product_code(name)
                if code:
                    by_code.setdefault(code, self.env["product.product"])
                    by_code[code] |= product
            if product.default_code:
                by_reference.setdefault(self._normalized(product.default_code), self.env["product.product"])
                by_reference[self._normalized(product.default_code)] |= product
                code = self._product_code(product.default_code)
                if code:
                    by_code.setdefault(code, self.env["product.product"])
                    by_code[code] |= product
        return by_name, by_reference, by_code

    def _find_product(self, product_name, reference, by_name, by_reference, by_code):
        normalized_name = self._normalized(product_name)
        if not normalized_name:
            raise ValidationError(_("El nombre del producto está vacío."))

        empty = self.env["product.product"]
        name_candidates = by_name.get(normalized_name, empty)
        if reference:
            reference_candidates = by_reference.get(self._normalized(reference), empty)
            if reference_candidates:
                matching = reference_candidates & name_candidates
                if len(matching) == 1:
                    return matching
                # A unique name is safer than a stale reference copied from an
                # older catalogue. Never assign a row to an unrelated product.
                if len(name_candidates) == 1:
                    return name_candidates
                if len(reference_candidates) == 1 and not name_candidates:
                    return reference_candidates
                if len(reference_candidates) > 1:
                    raise ValidationError(_(
                        "La referencia interna '%(reference)s' corresponde a varios productos. "
                        "Revise el catálogo.", reference=reference,
                    ))

        if len(name_candidates) == 1:
            return name_candidates

        code = self._product_code(product_name) or self._product_code(reference)
        code_candidates = by_code.get(code, empty) if code else empty
        if len(code_candidates) == 1:
            return code_candidates
        if name_candidates and code_candidates:
            matching = name_candidates & code_candidates
            if len(matching) == 1:
                return matching

        candidates = name_candidates or code_candidates
        if not candidates:
            suffix = _(" La referencia '%s' tampoco existe en Odoo.", reference) if reference else ""
            raise ValidationError(_("No se encontró el producto '%s'.", product_name) + suffix)
        if len(candidates) > 1:
            raise ValidationError(_(
                "Hay varios productos que coinciden con '%(name)s'. Complete una Referencia "
                "interna válida y existente en Odoo.", name=product_name,
            ))
        return candidates

    def _import_row(self, values, by_name, by_reference, by_code, discount_column):
        company = self.company_id
        company_name = self._clean_text(values[8])
        if company_name and self._normalized(company_name) != self._normalized(company.name):
            raise ValidationError(_("La compañía del Excel debe coincidir con '%s'.", company.name))
        product = self._find_product(values[0], values[1], by_name, by_reference, by_code)
        presentation_name = self._clean_text(values[2])
        if not presentation_name:
            raise ValidationError(_("El nombre de la presentación está vacío."))
        equivalence = values[3]
        try:
            units = float(str(equivalence).strip().replace(",", "."))
        except (TypeError, ValueError):
            raise ValidationError(_("La equivalencia debe ser numérica."))
        if not math.isfinite(units) or units <= 0:
            raise ValidationError(_("La equivalencia debe ser mayor que cero."))
        final_price = self._price(values[4])
        active = self._boolean(values[6])
        sequence = self._integer(values[7], _("Secuencia"), default=10)
        model = self.env["pos.product.presentation"]
        candidates = model.with_context(active_test=False).search([
            ("product_id", "=", product.id),
            ("company_id", "=", company.id),
        ])
        presentation = candidates.filtered(
            lambda record: self._normalized(record.name) == self._normalized(presentation_name)
        )[:1]
        data = {
            "name": presentation_name,
            "quantity_units": units,
            # Use the model's inverse so manual configuration and Excel imports
            # always share the exact same IVA conversion and precision.
            "final_price": final_price,
            "active": active,
            "sequence": sequence,
            "company_id": company.id,
        }
        if discount_column:
            discount = values[len(HEADERS)]
            if discount in (None, ""):
                discount = 0.0
            if isinstance(discount, bool) or not isinstance(discount, (int, float)) or not 0 <= discount <= 1:
                raise ValidationError(_("Escriba un descuento entre 0 % y 100 %, por ejemplo 5%."))
            data["discount_percent"] = discount * 100
        if presentation:
            presentation.write(data)
            return "updated"
        model.create({**data, "product_id": product.id})
        return "created"

    def action_import(self):
        self = self._for_selected_company()
        if not self.file:
            raise UserError(_("Seleccione el archivo Excel que desea importar."))
        if not self.filename or not self.filename.lower().endswith(".xlsx"):
            raise UserError(_("Seleccione un archivo con extensión .xlsx."))
        try:
            content = base64.b64decode(self.file)
            if len(content) > 10 * 1024 * 1024:
                raise UserError(_("El archivo supera el límite de 10 MB."))
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except UserError:
            raise
        except Exception as error:
            raise UserError(_("No se pudo leer el archivo Excel: %s", error)) from error
        if "Presentaciones" not in workbook.sheetnames:
            raise UserError(_("El archivo debe contener la hoja 'Presentaciones'."))
        sheet = workbook["Presentaciones"]
        headers = [self._clean_text(cell.value) for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
        if headers[:len(HEADERS)] != HEADERS:
            raise UserError(_("Las columnas no coinciden con la plantilla oficial. Descárguela nuevamente."))
        discount_column = headers[len(HEADERS):len(HEADERS) + 1] == [DISCOUNT_HEADER]
        value_count = len(HEADERS) + int(discount_column)
        by_name, by_reference, by_code = self._product_indexes()
        counters = {"created": 0, "updated": 0, "rejected": 0}
        errors = []
        processed = 0
        for row_number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), 2):
            values = list(row[:value_count]) + [None] * max(0, value_count - len(row))
            if not any(value not in (None, "") for value in values):
                continue
            # The downloaded template contains one product per row. Rows whose
            # presentation columns were not completed are intentionally ignored.
            if not any(value not in (None, "") for value in values[2:5]):
                continue
            processed += 1
            if processed > 10000:
                raise UserError(_("El archivo supera el máximo de 10,000 filas."))
            try:
                with self.env.cr.savepoint():
                    outcome = self._import_row(values, by_name, by_reference, by_code, discount_column)
                counters[outcome] += 1
            except Exception as error:
                counters["rejected"] += 1
                errors.append(_("Fila %(row)s: %(error)s", row=row_number, error=str(error)))
        summary = _(
            "Importación terminada.\nCreadas: %(created)s\nActualizadas: %(updated)s\nRechazadas: %(rejected)s",
            **counters,
        )
        if errors:
            summary += "\n\n" + _("Detalle de filas rechazadas:") + "\n" + "\n".join(errors)
        self.result = summary
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
