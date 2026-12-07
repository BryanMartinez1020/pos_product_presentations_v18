import base64
import io
from unittest.mock import patch

from openpyxl import Workbook
from lxml import html as lxml_html
from psycopg2.errors import UniqueViolation

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase
from odoo.tools.barcode import check_barcode_encoding


class TestPresentations(TransactionCase):
    def setUp(self):
        super().setUp()
        self.product = self.env["product.product"].create({
            "name": "Producto de prueba POS",
            "available_in_pos": True,
            "list_price": 2.5,
        })
        self.model = self.env["pos.product.presentation"]
        self.values = {
            "name": "Caja",
            "product_id": self.product.id,
            "quantity_units": 24,
            "price": 48,
        }

    def test_dynamic_equivalence(self):
        presentation = self.model.create(self.values)
        self.assertEqual(presentation.quantity_units * 3, 72)
        self.assertEqual(presentation.price * 3, 144)
        self.assertEqual(presentation.price / presentation.quantity_units, 2)

    def test_generate_barcode_retries_and_keeps_assigned_code(self):
        self.product.barcode = "2000000000015"
        self.model.create({**self.values, "barcode": "2000000000022", "active": False})
        presentation = self.model.create(self.values)
        with patch(
            "odoo.addons.pos_product_presentations_v18.models.presentation.secrets.randbelow",
            side_effect=[1, 2, 3],
        ):
            presentation.action_generate_barcode()
            presentation.action_generate_barcode()
        self.assertEqual(presentation.barcode, "2000000000039")
        self.assertTrue(check_barcode_encoding(presentation.barcode, "EAN13"))
        self.assertFalse(presentation.copy().barcode)

    def test_replace_legacy_barcode_explicitly(self):
        legacy = "PP0123456789ABCDEF"
        presentation = self.model.create({**self.values, "barcode": legacy})
        presentation.action_generate_barcode()
        self.assertEqual(presentation.barcode, legacy)
        presentation.action_replace_legacy_barcode()
        self.assertTrue(check_barcode_encoding(presentation.barcode, "EAN13"))
        self.assertFalse(presentation.has_legacy_generated_barcode)
        with self.assertRaises(UserError):
            presentation.action_replace_legacy_barcode()

    def test_barcode_conflicts(self):
        self.product.barcode = "000123456789"
        packaging = self.env["product.packaging"].create({
            "name": "Paquete",
            "product_id": self.product.id,
            "barcode": "PKG-001",
        })
        for barcode in (self.product.barcode, packaging.barcode, "invalid code"):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.model.create({**self.values, "barcode": barcode})

        barcode = "BOX-001"
        self.model.create({**self.values, "barcode": barcode, "active": False})
        with self.assertRaises(UniqueViolation), self.env.cr.savepoint():
            self.model.create({**self.values, "barcode": barcode}).flush_recordset(["barcode"])
        for record in (self.product, packaging):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                record.barcode = barcode

    def test_print_barcode_sheet_from_presentation(self):
        presentation = self.model.create({**self.values, "barcode": "000123456789"})
        window = presentation.action_print_barcode()
        self.assertEqual(window["target"], "new")
        self.assertEqual(window["context"]["default_presentation_id"], presentation.id)

        wizard = self.env[window["res_model"]].with_context(**window["context"]).create({
            "quantity": 15,
            "extra_html": "<p>Contenido de prueba</p>",
        })
        action = wizard.action_print()
        self.assertEqual(action["report_type"], "qweb-pdf")
        html, _format = self.env["ir.actions.report"]._render_qweb_html(
            action["report_name"], wizard.ids
        )
        pages = lxml_html.fromstring(html).xpath("//div[@class='o_label_sheet']")
        self.assertEqual(len(pages), 2)
        for page, count in zip(pages, (14, 1)):
            labels = page.xpath(".//td[not(contains(@style, 'visibility:hidden'))]")
            self.assertEqual(len(labels), count)
            for label in labels:
                self.assertIn("000123456789", label.text_content())
                self.assertIn("Contenido de prueba", label.text_content())

    def test_print_zpl_and_validate_quantity(self):
        presentation = self.model.create({**self.values, "barcode": "BOX>001"})
        wizard = self.env["pos.presentation.label.layout"].create({
            "presentation_id": presentation.id,
            "quantity": 0,
            "print_format": "zplxprice",
        })
        with self.assertRaises(UserError):
            wizard.action_print()
        wizard.quantity = 3
        action = wizard.action_print()
        self.assertEqual(action["report_type"], "qweb-text")
        zpl, _format = self.env["ir.actions.report"]._render_qweb_text(
            action["report_name"], wizard.ids
        )
        self.assertEqual(zpl.count(b"^XA"), 3)
        self.assertEqual(zpl.count(b"^XZ"), 3)
        self.assertIn(b"_42_4F_58_3E_30_30_30_31", zpl)

    def test_product_template_web_save_returns_new_presentation(self):
        template = self.product.product_tmpl_id.with_context(default_product_id=self.product.id)
        specification = {"pos_presentation_ids": {"fields": {"name": {}}}}
        self.assertFalse(template.web_read(specification)[0]["pos_presentation_ids"])

        result = template.web_save({
            "pos_presentation_ids": [Command.create(self.values)],
        }, specification)

        self.assertEqual(result[0]["pos_presentation_ids"], [{
            "id": self.product.pos_presentation_ids.id,
            "name": "Caja",
        }])

    def test_final_price_keeps_tax_precision(self):
        presentation = self.model.create({
            "name": "Caja",
            "product_id": self.product.id,
            "quantity_units": 4,
            "final_price": 6,
        })
        self.assertAlmostEqual(presentation.price, 6 / 1.13, places=7)
        self.assertEqual(presentation.final_price, 6)
        self.assertAlmostEqual((presentation.price / 4) * 6 * 1.13, 9, places=6)

    def test_reject_nonpositive_equivalence(self):
        with self.assertRaises(ValidationError):
            self.model.create({**self.values, "quantity_units": 0})

    def test_reject_negative_price(self):
        with self.assertRaises(ValidationError):
            self.model.create({**self.values, "price": -1})

    def test_order_line_snapshot_validation(self):
        presentation = self.model.create(self.values)
        order = self.env["pos.order"].new({})
        line = self.env["pos.order.line"].new({
            "order_id": order,
            "product_id": self.product,
            "qty": 24,
            "presentation_id": presentation,
            "presentation_name": "Caja",
            "presentation_qty": 1,
            "presentation_extra_qty": 0,
            "presentation_factor": 24,
            "presentation_price": 48,
        })
        line._check_presentation_snapshot()
        line.qty = 23
        with self.assertRaises(ValidationError):
            line._check_presentation_snapshot()

    def test_order_line_snapshot_with_extra_units(self):
        presentation = self.model.create({
            **self.values,
            "quantity_units": 4,
            "price": 6,
        })
        order = self.env["pos.order"].new({})
        line = self.env["pos.order.line"].new({
            "order_id": order,
            "product_id": self.product,
            "qty": 11,
            "presentation_id": presentation,
            "presentation_name": "Caja",
            "presentation_qty": 2,
            "presentation_extra_qty": 3,
            "presentation_factor": 4,
            "presentation_price": 6,
        })
        line._check_presentation_snapshot()
        line.qty = 10
        with self.assertRaises(ValidationError):
            line._check_presentation_snapshot()

    def test_negative_snapshot_supports_refunds(self):
        presentation = self.model.create(self.values)
        order = self.env["pos.order"].new({})
        line = self.env["pos.order.line"].new({
            "order_id": order,
            "product_id": self.product,
            "qty": -24,
            "presentation_id": presentation,
            "presentation_name": "Caja",
            "presentation_qty": -1,
            "presentation_extra_qty": 0,
            "presentation_factor": 24,
            "presentation_price": 48,
        })
        line._check_presentation_snapshot()

    def test_excel_import_creates_and_updates_presentations(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Presentaciones"
        sheet.append([
            "Nombre del producto", "Referencia interna", "Nombre de presentación",
            "Equivalencia", "Precio final con IVA", "Precio sin IVA (calculado)",
            "Activo", "Secuencia", "Compañía",
        ])
        sheet.append([self.product.name, "", "Caja", 24, 48, "", "Sí", 5, self.env.company.name])
        output = io.BytesIO()
        workbook.save(output)
        wizard = self.env["pos.presentation.import.wizard"].create({
            "filename": "presentaciones.xlsx",
            "file": base64.b64encode(output.getvalue()),
        })
        wizard.action_import()
        presentation = self.model.search([
            ("product_id", "=", self.product.id),
            ("name", "=", "Caja"),
        ])
        self.assertEqual(len(presentation), 1)
        self.assertEqual(presentation.quantity_units, 24)
        self.assertAlmostEqual(presentation.price, 48 / 1.13, places=7)
        self.assertEqual(presentation.final_price, 48)
        self.assertIn("Creadas: 1", wizard.result)

        sheet["E2"] = 45
        output = io.BytesIO()
        workbook.save(output)
        wizard.write({"file": base64.b64encode(output.getvalue())})
        wizard.action_import()
        self.assertAlmostEqual(presentation.price, 45 / 1.13, places=7)
        self.assertIn("Actualizadas: 1", wizard.result)

        sheet["I2"] = "Compañía distinta"
        sheet["E2"] = 60
        output = io.BytesIO()
        workbook.save(output)
        wizard.file = base64.b64encode(output.getvalue())
        wizard.action_import()
        self.assertIn("Rechazadas: 1", wizard.result)
        self.assertEqual(presentation.final_price, 45)

        sheet["J1"] = "Descuento (%)"
        sheet["I2"] = self.env.company.name
        sheet["J2"] = 0.05
        output = io.BytesIO()
        workbook.save(output)
        wizard.file = base64.b64encode(output.getvalue())
        wizard.action_import()
        self.assertIn("Actualizadas: 1", wizard.result)
        self.assertEqual(presentation.discount_percent, 5)
        self.assertEqual(presentation.discounted_final_price, 57)
        self.assertAlmostEqual(presentation.discounted_price, 57 / 1.13, places=7)

    def test_excel_template_has_required_first_column(self):
        other_company = self.env["res.company"].create({"name": "Otra compañía"})
        excluded_product = self.env["product.product"].create({
            "name": "Producto de otra compañía",
            "company_id": other_company.id,
        })
        wizard = self.env["pos.presentation.import.wizard"].create({})
        wizard.action_download_template()
        workbook = __import__("openpyxl").load_workbook(io.BytesIO(
            base64.b64decode(wizard.template_file)
        ), read_only=True)
        self.assertEqual(workbook["Presentaciones"]["A1"].value, "Nombre del producto")
        product_names = [row[0] for row in workbook["Presentaciones"].iter_rows(
            min_row=2, values_only=True
        )]
        self.assertIn(self.product.name, product_names)
        self.assertNotIn(excluded_product.name, product_names)
        self.assertTrue(all(
            row[8] == wizard.company_id.name
            for row in workbook["Presentaciones"].iter_rows(min_row=2, values_only=True)
        ))
        formula_workbook = __import__("openpyxl").load_workbook(io.BytesIO(
            base64.b64decode(wizard.template_file)
        ), data_only=False)
        formulas = [row[5] for row in formula_workbook["Presentaciones"].iter_rows(
            min_row=2, values_only=True
        )]
        self.assertTrue(any(formula and "/1.13" in formula for formula in formulas))
        self.assertTrue(any(formula and "ROUND" in formula for formula in formulas))

    def test_import_product_lookup_tolerates_stale_reference_and_accents(self):
        product = self.env["product.product"].create({
            "name": "Bálsamo líquido LAB-42",
            "default_code": "7701-028Z",
        })
        wizard = self.env["pos.presentation.import.wizard"].create({})
        by_name, by_reference, by_code = wizard._product_indexes()

        found = wizard._find_product(
            "Balsamo liquido LAB-42", "7701-028", by_name, by_reference, by_code
        )
        self.assertEqual(found, product)

    def test_import_product_lookup_uses_unique_code_from_name(self):
        product = self.env["product.product"].create({
            "name": "Brillo intenso CRM-03",
        })
        wizard = self.env["pos.presentation.import.wizard"].create({})
        by_name, by_reference, by_code = wizard._product_indexes()

        found = wizard._find_product(
            "Brillo labial CRM-03", "7301-486", by_name, by_reference, by_code
        )
        self.assertEqual(found, product)

    def _sale_presentation_setup(self):
        presentations = self.model.create([
            {"name": "Blíster", "product_id": self.product.id,
             "quantity_units": 1, "final_price": 2},
            {"name": "Caja", "product_id": self.product.id,
             "quantity_units": 4, "final_price": 6},
            {"name": "Fardo", "product_id": self.product.id,
             "quantity_units": 12, "final_price": 15},
        ])
        partner = self.env["res.partner"].create({"name": "Cliente de prueba"})
        order = self.env["sale.order"].new({
            "partner_id": partner,
            "company_id": self.env.company,
        })
        line = self.env["sale.order.line"].new({
            "order_id": order,
            "product_id": self.product,
            "product_uom": self.product.uom_id,
            "product_uom_qty": 1,
            "price_unit": self.product.list_price,
        })
        return line, presentations

    def test_sale_order_uses_same_tier_logic(self):
        line, presentations = self._sale_presentation_setup()
        blister, box, bale = presentations.sorted("quantity_units")

        line._onchange_product_sale_presentation()
        self.assertEqual(line.presentation_id, blister)
        self.assertEqual(line.product_uom_qty, 1)

        line.presentation_id = box
        line.presentation_extra_qty = 3
        line._onchange_sale_presentation()
        self.assertEqual(line.product_uom_qty, 7)
        self.assertAlmostEqual(line.price_unit, (6 / 1.13) / 4, places=7)
        self.assertAlmostEqual(line.presentation_max_extra, 8 - box._quantity_step())
        self.assertEqual(line.presentation_summary, "1 × Caja + 3 unidades")
        line._check_sale_presentation()

        line.presentation_id = bale
        line.presentation_extra_qty = 24
        line._onchange_sale_presentation()
        self.assertEqual(line.product_uom_qty, 36)
        self.assertFalse(line.presentation_has_limit)
        self.assertEqual(line.presentation_summary, "3 × Fardo")
        line._check_sale_presentation()

    def test_sale_order_rejects_quantity_above_next_tier(self):
        line, presentations = self._sale_presentation_setup()
        box = presentations.filtered(lambda presentation: presentation.quantity_units == 4)
        line.presentation_id = box
        line.presentation_extra_qty = 8
        line.product_uom_qty = 12
        line.price_unit = box.price / box.quantity_units
        with self.assertRaises(ValidationError):
            line._check_sale_presentation()

    def test_sale_order_create_rebuilds_readonly_values(self):
        line, presentations = self._sale_presentation_setup()
        box = presentations.filtered(lambda presentation: presentation.quantity_units == 4)
        values = line._normalized_sale_presentation_values({
            "presentation_id": box.id,
            "presentation_extra_qty": 2,
            # Simulate the stale values omitted/returned by a readonly web field.
            "product_uom_qty": 1,
            "price_unit": 99,
        })
        self.assertEqual(values["product_uom_qty"], 6)
        self.assertAlmostEqual(values["price_unit"], box.price / 4, places=8)

    def test_sale_order_ignores_inactive_presentations_and_other_companies(self):
        other_company = self.env["res.company"].create({"name": "Otra compañía"})
        self.model.create([
            {**self.values, "active": False},
            {**self.values, "company_id": other_company.id},
        ])
        partner = self.env["res.partner"].create({"name": "Cliente sin presentación"})
        order = self.env["sale.order"].new({
            "partner_id": partner,
            "company_id": self.env.company,
        })
        line = self.env["sale.order.line"].new({
            "order_id": order,
            "product_id": self.product,
        })
        line._onchange_product_sale_presentation()
        self.assertFalse(line.sale_presentation_eligible)
        self.assertFalse(line.presentation_id)
