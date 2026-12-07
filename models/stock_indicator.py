import math

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


def validate_stock_limits(minimum, medium):
    if not math.isfinite(minimum) or not math.isfinite(medium) or not 0 <= minimum < medium:
        raise ValidationError(_("El mínimo debe ser mayor o igual a cero y el límite medio debe ser mayor que el mínimo."))


class ResCompany(models.Model):
    _inherit = "res.company"

    presentation_stock_indicator_enabled = fields.Boolean(string="Semáforo de existencias")
    presentation_stock_indicator_minimum = fields.Float(
        string="Límite de stock mínimo", digits="Product Unit of Measure",
    )
    presentation_stock_indicator_medium = fields.Float(
        string="Límite de stock medio", default=10, digits="Product Unit of Measure",
    )

    @api.constrains(
        "presentation_stock_indicator_enabled",
        "presentation_stock_indicator_minimum",
        "presentation_stock_indicator_medium",
    )
    def _check_stock_indicator_limits(self):
        for company in self.filtered("presentation_stock_indicator_enabled"):
            validate_stock_limits(
                company.presentation_stock_indicator_minimum, company.presentation_stock_indicator_medium,
            )


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    presentation_stock_indicator_enabled = fields.Boolean(string="Semáforo de existencias")
    presentation_stock_indicator_minimum = fields.Float(
        string="Límite de stock mínimo", digits="Product Unit of Measure",
    )
    presentation_stock_indicator_medium = fields.Float(
        string="Límite de stock medio", digits="Product Unit of Measure",
    )

    @api.model
    def get_values(self):
        values = super().get_values()
        company = self.env.company
        values.update(
            presentation_stock_indicator_enabled=company.presentation_stock_indicator_enabled,
            presentation_stock_indicator_minimum=company.presentation_stock_indicator_minimum,
            presentation_stock_indicator_medium=company.presentation_stock_indicator_medium,
        )
        return values

    def set_values(self):
        super().set_values()
        self.company_id.write({
            "presentation_stock_indicator_enabled": self.presentation_stock_indicator_enabled,
            "presentation_stock_indicator_minimum": self.presentation_stock_indicator_minimum,
            "presentation_stock_indicator_medium": self.presentation_stock_indicator_medium,
        })


class ProductTemplate(models.Model):
    _inherit = "product.template"

    presentation_stock_indicator_custom = fields.Boolean(
        string="Usar límites propios", company_dependent=True,
    )
    presentation_stock_indicator_minimum = fields.Float(
        string="Límite de stock mínimo", company_dependent=True, digits="Product Unit of Measure",
    )
    presentation_stock_indicator_medium = fields.Float(
        string="Límite de stock medio", company_dependent=True, default=10,
        digits="Product Unit of Measure",
    )
    presentation_stock_indicator_state = fields.Selection([
        ("empty", "Sin existencias"),
        ("minimum", "Stock mínimo"),
        ("medium", "Stock medio"),
        ("available", "Stock disponible"),
    ], string="Semáforo de existencias", compute="_compute_presentation_stock_indicator_state")

    @api.constrains(
        "presentation_stock_indicator_custom",
        "presentation_stock_indicator_minimum",
        "presentation_stock_indicator_medium",
    )
    def _check_stock_indicator_limits(self):
        for product in self.filtered("presentation_stock_indicator_custom"):
            validate_stock_limits(
                product.presentation_stock_indicator_minimum, product.presentation_stock_indicator_medium,
            )

    @api.depends(
        "is_storable", "qty_available", "presentation_stock_indicator_custom",
        "presentation_stock_indicator_minimum", "presentation_stock_indicator_medium",
    )
    @api.depends_context(
        "company", "allowed_company_ids", "location", "warehouse_id",
        "lot_id", "owner_id", "package_id", "from_date", "to_date", "is_storable",
    )
    def _compute_presentation_stock_indicator_state(self):
        company = self.env.company
        self.presentation_stock_indicator_state = False
        if not company.presentation_stock_indicator_enabled:
            return

        products = self.filtered("is_storable")
        for product in products:
            if product.presentation_stock_indicator_custom:
                minimum = product.presentation_stock_indicator_minimum
                medium = product.presentation_stock_indicator_medium
            else:
                minimum = company.presentation_stock_indicator_minimum
                medium = company.presentation_stock_indicator_medium

            quantity = product.qty_available
            if quantity <= 0:
                state = "empty"
            elif quantity <= minimum:
                state = "minimum"
            elif quantity <= medium:
                state = "medium"
            else:
                state = "available"
            product.presentation_stock_indicator_state = state
