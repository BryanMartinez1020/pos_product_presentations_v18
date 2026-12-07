import math
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare


class ResCompany(models.Model):
    _inherit = "res.company"

    presentation_pos_stock_enabled = fields.Boolean(string="Restringir ventas por stock mínimo")
    presentation_pos_stock_minimum = fields.Float(
        string="Stock mínimo", digits="Product Unit of Measure",
    )

    @api.constrains("presentation_pos_stock_minimum")
    def _check_presentation_pos_stock_minimum(self):
        for company in self:
            minimum = company.presentation_pos_stock_minimum
            if not math.isfinite(minimum) or minimum < 0:
                raise ValidationError(_("El stock mínimo debe ser un número mayor o igual a cero."))


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    presentation_pos_stock_enabled = fields.Boolean(
        related="company_id.presentation_pos_stock_enabled", readonly=False,
    )
    presentation_pos_stock_minimum = fields.Float(
        related="company_id.presentation_pos_stock_minimum", readonly=False,
    )


class PosConfig(models.Model):
    _inherit = "pos.config"

    presentation_pos_stock_enabled = fields.Boolean(
        related="company_id.presentation_pos_stock_enabled",
    )

    @api.model
    def _load_pos_data_fields(self, config_id):
        loaded = super()._load_pos_data_fields(config_id)
        # An empty list already loads all fields, including the related flag.
        if loaded and "presentation_pos_stock_enabled" not in loaded:
            return [*loaded, "presentation_pos_stock_enabled"]
        return loaded

    def _presentation_pos_stock_error(self, quantities, *, with_details=False):
        self.ensure_one()
        if not self.presentation_pos_stock_enabled or not quantities:
            return False
        company = self.company_id
        product_model = self.env["product.product"]
        products = product_model.search([
            ("id", "in", list(quantities)),
            ("is_storable", "=", True),
            *product_model._check_company_domain(company),
        ])
        if not products:
            return False
        location = self.picking_type_id.default_location_src_id
        if not location:
            return _("No se pudo verificar el stock. Configure la ubicación de origen de este punto de venta.")

        stock_products = products.sudo().with_context(
            allowed_company_ids=company.ids, location=location.id,
            warehouse_id=False, strict=False, lot_id=None, owner_id=None,
            package_id=None, from_date=None, to_date=None,
        )
        # Paid orders from sessions configured to update at closing have not
        # yet consumed stock in Inventory.
        pending = self.env["pos.order.line"].sudo()._read_group(
            [
                ("product_id", "in", products.ids),
                ("qty", ">", 0),
                ("order_id.company_id", "=", company.id),
                ("order_id.state", "in", ["paid", "done", "invoiced"]),
                ("order_id.session_id.update_stock_at_closing", "=", True),
                ("order_id.session_id.state", "!=", "closed"),
                ("order_id.picking_ids", "=", False),
                ("order_id.shipping_date", "=", False),
                ("order_id.config_id.picking_type_id.default_location_src_id", "child_of", location.id),
            ],
            ["product_id"],
            ["qty:sum"],
        )
        pending_by_product = {product.id: quantity for product, quantity in pending}
        minimum = company.presentation_pos_stock_minimum
        for product in stock_products:
            available = product.free_qty - pending_by_product.get(product.id, 0)
            requested = quantities[product.id]
            if float_compare(available - requested, minimum,
                             precision_rounding=product.uom_id.rounding) < 0:
                details = {
                    "product": product.with_context(display_default_code=False).display_name,
                    "available": f"{available:g}",
                    "requested": f"{requested:g}",
                    "minimum": f"{minimum:g}",
                    "unit": product.uom_id.display_name,
                }
                if with_details:
                    return details
                return _(
                    "No se puede vender %(product)s por stock bajo. "
                    "Disponible: %(available)s %(unit)s. Solicitado: %(requested)s %(unit)s. "
                    "Stock mínimo: %(minimum)s %(unit)s.",
                    **details,
                )
        return False


class PosSession(models.Model):
    _inherit = "pos.session"

    def check_presentation_pos_stock(self, quantities):
        self.ensure_one()
        self.check_access("read")
        if not self.config_id.presentation_pos_stock_enabled:
            return False
        requested = {
            int(product_id): quantity
            for product_id, quantity in quantities.items()
            if isinstance(quantity, (int, float)) and math.isfinite(quantity) and quantity > 0
        }
        return self.config_id._presentation_pos_stock_error(requested, with_details=True)


class PosOrder(models.Model):
    _inherit = "pos.order"

    def _process_saved_order(self, draft):
        self.ensure_one()
        if not draft and self.state != "cancel" and self.config_id.presentation_pos_stock_enabled:
            requested = defaultdict(float)
            for line in self.lines:
                if line.qty > 0 and line.product_id.is_storable:
                    requested[line.product_id.id] += line.qty
            if message := self.config_id._presentation_pos_stock_error(requested):
                raise UserError(message)
        return super()._process_saved_order(draft)
