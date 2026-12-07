from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools.float_utils import float_compare


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    presentation_id = fields.Many2one("pos.product.presentation", ondelete="set null", readonly=True)
    presentation_name = fields.Char(readonly=True)
    presentation_qty = fields.Integer(readonly=True)
    presentation_extra_qty = fields.Float(digits="Product Unit of Measure", readonly=True)
    presentation_factor = fields.Float(digits="Product Unit of Measure", readonly=True)
    presentation_price = fields.Float(digits=(16, 8), readonly=True)

    @api.model
    def _load_pos_data_fields(self, config_id):
        return super()._load_pos_data_fields(config_id) + [
            "presentation_id", "presentation_name", "presentation_qty", "presentation_extra_qty",
            "presentation_factor", "presentation_price",
        ]

    @api.constrains(
        "presentation_id", "presentation_name", "presentation_qty", "presentation_extra_qty",
        "presentation_factor", "presentation_price", "qty", "product_id",
    )
    def _check_presentation_snapshot(self):
        for line in self:
            if not line.presentation_id:
                continue
            if line.presentation_id.product_id != line.product_id:
                raise ValidationError(_("La presentación no corresponde al producto."))
            if (not line.presentation_name or not line.presentation_qty
                    or line.presentation_factor <= 0):
                raise ValidationError(_("Cantidad comercial o factor no válidos."))
            if line.presentation_price < 0:
                raise ValidationError(_("El precio de la presentación no puede ser negativo."))
            order_company = line.order_id.company_id
            if order_company and line.presentation_id.company_id != order_company:
                raise ValidationError(_("La presentación no pertenece a la compañía del pedido."))
            expected = (
                line.presentation_qty * line.presentation_factor
                + line.presentation_extra_qty
            )
            if float_compare(line.qty, expected, precision_rounding=line.product_id.uom_id.rounding):
                raise ValidationError(_("La cantidad física no coincide con la presentación."))
