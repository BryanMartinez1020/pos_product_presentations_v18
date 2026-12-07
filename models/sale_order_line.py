from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools.float_utils import float_compare, float_round


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    sale_presentation_eligible = fields.Boolean(
        compute="_compute_sale_presentation_data", string="Usa presentaciones"
    )
    presentation_id = fields.Many2one(
        "pos.product.presentation", string="Presentación", check_company=True, copy=True
    )
    presentation_extra_qty = fields.Float(
        digits="Product Unit of Measure",
        string="Unidades adicionales", default=0, copy=True,
        help="Unidades adicionales que conservarán el precio unitario de la presentación elegida.",
    )
    presentation_has_limit = fields.Boolean(compute="_compute_sale_presentation_data")
    presentation_max_extra = fields.Float(compute="_compute_sale_presentation_data", digits="Product Unit of Measure")
    presentation_unit_final_price = fields.Monetary(
        string="Precio final por unidad", compute="_compute_sale_presentation_data",
        currency_field="currency_id",
    )
    presentation_summary = fields.Char(
        string="Detalle de presentación", compute="_compute_sale_presentation_data"
    )

    def _available_sale_presentations(self):
        self.ensure_one()
        if not self.product_id:
            return self.env["pos.product.presentation"]
        company = self.order_id.company_id or self.company_id or self.env.company
        return self.product_id.pos_presentation_ids.filtered(
            lambda presentation: presentation.active and presentation.company_id == company
        ).sorted(key=lambda presentation: (
            presentation.quantity_units, presentation.sequence, presentation.id
        ))

    def _next_sale_presentation(self):
        self.ensure_one()
        if not self.presentation_id:
            return self.env["pos.product.presentation"]
        return self._available_sale_presentations().filtered(
            lambda presentation: presentation.quantity_units > self.presentation_id.quantity_units
        )[:1]

    def _max_sale_extra_quantity(self, next_presentation):
        self.ensure_one()
        step = self.presentation_id._quantity_step()
        return max(0, float_round(
            next_presentation.quantity_units - self.presentation_id.quantity_units - step,
            precision_rounding=step,
        ))

    @api.depends(
        "product_id", "product_id.pos_presentation_ids.active",
        "product_id.pos_presentation_ids.company_id",
        "product_id.pos_presentation_ids.quantity_units", "presentation_id",
        "presentation_extra_qty", "order_id.company_id", "presentation_id.discounted_final_price",
    )
    def _compute_sale_presentation_data(self):
        for line in self:
            presentations = line._available_sale_presentations()
            line.sale_presentation_eligible = bool(presentations)
            line.presentation_has_limit = False
            line.presentation_max_extra = 0
            line.presentation_unit_final_price = 0.0
            line.presentation_summary = False
            if not line.presentation_id:
                continue

            next_presentation = line._next_sale_presentation()
            if next_presentation:
                line.presentation_has_limit = True
                line.presentation_max_extra = line._max_sale_extra_quantity(next_presentation)

            factor = line.presentation_id.quantity_units
            total_units = factor + max(line.presentation_extra_qty, 0)
            step = line.presentation_id._quantity_step()
            package_count = int(float_round(total_units / factor, precision_digits=10))
            remainder = float_round(total_units - package_count * factor, precision_rounding=step)
            line.presentation_unit_final_price = line.presentation_id.discounted_final_price / factor
            line.presentation_summary = (
                _("%(count)s × %(name)s + %(extra)s unidades", count=package_count,
                  name=line.presentation_id.name, extra=f"{remainder:g}")
                if remainder
                else _("%(count)s × %(name)s", count=package_count, name=line.presentation_id.name)
            )

    def _apply_sale_presentation(self):
        for line in self:
            presentation = line.presentation_id
            if not presentation:
                continue
            line.product_uom = line.product_id.uom_id
            line.product_uom_qty = presentation.quantity_units + max(line.presentation_extra_qty, 0)
            line.price_unit = presentation.discounted_price / presentation.quantity_units
            line.technical_price_unit = line.price_unit

    @api.model
    def _normalized_sale_presentation_values(self, values, current_line=None):
        """Rebuild protected quantity/price fields before persistence.

        Readonly fields changed by an onchange are not guaranteed to be sent by
        the web client. The presentation and its extra quantity are the source
        of truth, so derive the physical values again on the server.
        """
        presentation_id = values.get("presentation_id")
        if presentation_id is None and current_line:
            presentation = current_line.presentation_id
        else:
            presentation = self.env["pos.product.presentation"].browse(presentation_id).exists()
        if not presentation:
            return values
        extra_units = values.get(
            "presentation_extra_qty",
            current_line.presentation_extra_qty if current_line else 0,
        )
        normalized = dict(values)
        normalized.update({
            "product_uom_qty": presentation.quantity_units + max(extra_units, 0),
            "price_unit": presentation.discounted_price / presentation.quantity_units,
            "technical_price_unit": presentation.discounted_price / presentation.quantity_units,
        })
        return normalized

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._normalized_sale_presentation_values(values) for values in vals_list]
        return super().create(vals_list)

    def write(self, values):
        if not ({"presentation_id", "presentation_extra_qty"} & values.keys()):
            return super().write(values)
        result = True
        for line in self:
            normalized = self._normalized_sale_presentation_values(values, current_line=line)
            result = super(SaleOrderLine, line).write(normalized) and result
        return result

    @api.onchange("product_id")
    def _onchange_product_sale_presentation(self):
        for line in self:
            line.presentation_id = False
            line.presentation_extra_qty = 0
            presentations = line._available_sale_presentations()
            if presentations:
                line.presentation_id = presentations[0]
                line._apply_sale_presentation()

    @api.onchange("presentation_id", "presentation_extra_qty")
    def _onchange_sale_presentation(self):
        for line in self:
            if not line.presentation_id:
                continue
            if line.presentation_extra_qty < 0:
                line.presentation_extra_qty = 0
                return {"warning": {
                    "title": _("Cantidad no válida"),
                    "message": _("Las unidades adicionales no pueden ser negativas."),
                }}
            next_presentation = line._next_sale_presentation()
            maximum = (
                line._max_sale_extra_quantity(next_presentation)
                if next_presentation else None
            )
            if maximum is not None and line.presentation_extra_qty > maximum:
                line.presentation_extra_qty = maximum
                line._apply_sale_presentation()
                return {"warning": {
                    "title": _("Seleccione la siguiente presentación"),
                    "message": _(
                        "%(presentation)s permite como máximo %(maximum)s unidades adicionales. "
                        "Para %(units)s unidades seleccione %(next_presentation)s.",
                        presentation=line.presentation_id.name,
                        maximum=maximum,
                        units=next_presentation.quantity_units,
                        next_presentation=next_presentation.name,
                    ),
                }}
            line._apply_sale_presentation()

    @api.depends("product_id", "product_uom", "product_uom_qty", "presentation_id")
    def _compute_price_unit(self):
        super()._compute_price_unit()
        for line in self.filtered("presentation_id"):
            line.price_unit = line.presentation_id.discounted_price / line.presentation_id.quantity_units
            line.technical_price_unit = line.price_unit

    @api.constrains(
        "product_id", "presentation_id", "presentation_extra_qty",
        "product_uom_qty", "price_unit", "company_id",
    )
    def _check_sale_presentation(self):
        for line in self.filtered("presentation_id"):
            presentation = line.presentation_id
            if presentation.product_id != line.product_id:
                raise ValidationError(_("La presentación no corresponde al producto de la línea."))
            if presentation.company_id != (line.order_id.company_id or line.company_id):
                raise ValidationError(_("La presentación no pertenece a la compañía del pedido."))
            if line.presentation_extra_qty < 0:
                raise ValidationError(_("Las unidades adicionales no pueden ser negativas."))
            step = presentation._quantity_step()
            rounded_extra = float_round(line.presentation_extra_qty, precision_rounding=step)
            if abs(line.presentation_extra_qty - rounded_extra) > step * 1e-8:
                raise ValidationError(_("Las unidades adicionales deben respetar el incremento de %s.", step))
            next_presentation = line._next_sale_presentation()
            if next_presentation:
                maximum = line._max_sale_extra_quantity(next_presentation)
                if line.presentation_extra_qty > maximum:
                    raise ValidationError(_(
                        "La presentación %(presentation)s admite como máximo %(maximum)s "
                        "unidades adicionales antes de %(next_presentation)s.",
                        presentation=presentation.name,
                        maximum=maximum,
                        next_presentation=next_presentation.name,
                    ))
            expected_quantity = presentation.quantity_units + line.presentation_extra_qty
            if float_compare(
                line.product_uom_qty, expected_quantity,
                precision_rounding=line.product_uom.rounding,
            ):
                raise ValidationError(_("La cantidad física no coincide con la presentación elegida."))
            expected_price = presentation.discounted_price / presentation.quantity_units
            if float_compare(line.price_unit, expected_price, precision_digits=8):
                raise ValidationError(_("El precio unitario no coincide con la presentación elegida."))
