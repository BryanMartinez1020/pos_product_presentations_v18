import math
import re
import secrets

from psycopg2.errors import UniqueViolation

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_round
from odoo.tools.barcode import get_barcode_check_digit


class ProductPresentation(models.Model):
    _name = "pos.product.presentation"
    _description = "Presentación comercial POS"
    _inherit = ["pos.load.mixin"]
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.product", required=True, ondelete="cascade", index=True)
    barcode = fields.Char(string="Código de barras", copy=False, trim=True)
    has_legacy_generated_barcode = fields.Boolean(compute="_compute_has_legacy_generated_barcode")
    quantity_units = fields.Float(required=True, default=1, digits="Product Unit of Measure")
    # Keep enough precision to reverse an included percentage without losing
    # cents when Odoo applies the tax again to each commercial presentation.
    price = fields.Float(required=True, default=0, digits=(16, 8))
    final_price = fields.Float(
        string="Precio antes del descuento con IVA (13%)",
        compute="_compute_final_price",
        inverse="_inverse_final_price",
        store=True,
        digits=(16, 2),
        help="Precio de la presentación antes del descuento. Internamente se divide entre 1.13 para conservar la precisión fiscal.",
    )
    discount_percent = fields.Float(string="Descuento (%)", digits=(5, 2), default=0.0)
    discounted_final_price = fields.Float(
        string="Precio con descuento e IVA", compute="_compute_discounted_prices", digits=(16, 2),
    )
    discounted_price = fields.Float(
        string="Precio con descuento sin IVA", compute="_compute_discounted_prices", digits=(16, 8),
    )
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", store=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ("barcode_uniq", "UNIQUE(barcode)", "El código de barras ya pertenece a otra presentación."),
    ]

    @api.constrains("barcode")
    def _check_presentation_barcode(self):
        for presentation in self.filtered("barcode"):
            barcode = presentation.barcode
            if not re.fullmatch(r"[!-~]{3,48}", barcode):
                raise ValidationError(_("El código debe tener de 3 a 48 caracteres ASCII imprimibles, sin espacios."))
            if presentation._barcode_used_by_product(barcode):
                raise ValidationError(_("El código de barras ya pertenece a un producto o a un embalaje."))

    @api.model
    def _barcode_used_by_product(self, barcode):
        return any(
            self.env[model].sudo().with_context(active_test=False).search_count(
                [("barcode", "=", barcode)], limit=1
            )
            for model in ("product.product", "product.packaging")
        )

    @api.model
    def _check_barcodes_not_assigned_to_presentations(self, barcodes):
        if barcodes and self.sudo().with_context(active_test=False).search_count(
            [("barcode", "in", barcodes)], limit=1
        ):
            raise ValidationError(_("El código de barras ya pertenece a una presentación."))

    @api.depends("barcode")
    def _compute_has_legacy_generated_barcode(self):
        for presentation in self:
            presentation.has_legacy_generated_barcode = bool(
                re.fullmatch(r"PP[0-9A-F]{16}", presentation.barcode or "")
            )

    def action_generate_barcode(self):
        self.ensure_one()
        self.check_access("write")
        if self.barcode:
            return
        self._assign_generated_barcode()

    def action_replace_legacy_barcode(self):
        self.ensure_one()
        self.check_access("write")
        if not self.has_legacy_generated_barcode:
            raise UserError(_("Solo se pueden reemplazar con esta acción los códigos generados en el formato PP anterior."))
        self._assign_generated_barcode()

    def _assign_generated_barcode(self):
        presentations = self.sudo().with_context(active_test=False)
        for _attempt in range(10):
            # An internal EAN-13 uses fewer bars than the old alphanumeric code.
            base = f"20{secrets.randbelow(10**10):010d}"
            barcode = f"{base}{get_barcode_check_digit(base + '0')}"
            if (presentations.search_count([("barcode", "=", barcode)], limit=1)
                    or self._barcode_used_by_product(barcode)):
                continue
            try:
                with self.env.cr.savepoint():
                    self.barcode = barcode
                    self.flush_recordset(["barcode"])
            except UniqueViolation as error:
                if error.diag.constraint_name != f"{self._table}_barcode_uniq":
                    raise
            else:
                return
        raise UserError(_("No se pudo generar un código disponible. Inténtelo de nuevo."))

    def action_print_barcode(self):
        self.ensure_one()
        self.check_access("read")
        if not self.barcode:
            raise UserError(_("Ingrese o genere un código de barras antes de imprimir."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Elegir diseño de etiquetas"),
            "res_model": "pos.presentation.label.layout",
            "views": [(self.env.ref("pos_product_presentations_v18.presentation_label_layout_form").id, "form")],
            "target": "new",
            "context": {"default_presentation_id": self.id},
        }

    @api.depends("price")
    def _compute_final_price(self):
        for rec in self:
            rec.final_price = round(rec.price * 1.13, 2)

    def _inverse_final_price(self):
        for rec in self:
            rec.price = round(rec.final_price / 1.13, 8)

    @api.depends("price", "final_price", "discount_percent")
    def _compute_discounted_prices(self):
        for rec in self:
            net = float_round(rec.final_price * (1 - rec.discount_percent / 100), precision_digits=2)
            rec.discounted_final_price = net
            rec.discounted_price = round(net / 1.13, 8) if rec.discount_percent else rec.price

    @api.constrains("quantity_units", "price", "product_id", "company_id", "discount_percent")
    def _validate_presentation(self):
        for rec in self:
            if not math.isfinite(rec.quantity_units) or rec.quantity_units <= 0:
                raise ValidationError(_("La equivalencia debe ser mayor que cero."))
            step = rec._quantity_step()
            if not math.isclose(rec.quantity_units, float_round(rec.quantity_units, precision_rounding=step),
                                rel_tol=0, abs_tol=step * 1e-8):
                raise ValidationError(_("La equivalencia debe respetar el incremento de %s de la unidad de inventario.", step))
            if not 0 <= rec.discount_percent <= 100:
                raise ValidationError(_("El descuento debe estar entre 0 y 100 %."))
            if rec.price < 0:
                raise ValidationError(_("El precio no puede ser negativo."))
            if rec.product_id.company_id and rec.product_id.company_id != rec.company_id:
                raise ValidationError(_("La presentación debe pertenecer a la compañía del producto."))

    def _quantity_step(self):
        self.ensure_one()
        precision = self.env["decimal.precision"].precision_get("Product Unit of Measure")
        return max(self.product_id.uom_id.rounding, 10 ** -precision)

    @api.model
    def _load_pos_data_domain(self, data):
        config = self.env["pos.config"].browse(data["pos.config"]["data"][0]["id"])
        return self._presentation_pos_domain(config)

    @api.model
    def _presentation_pos_domain(self, config):
        return [
            ("active", "=", True),
            ("company_id", "=", config.company_id.id),
            ("product_id", "any", config._get_available_product_domain()),
        ]

    @api.model
    def _load_pos_data_fields(self, config_id):
        return ["id", "name", "sequence", "product_id", "barcode", "quantity_units",
                "price", "discounted_price", "currency_id"]
