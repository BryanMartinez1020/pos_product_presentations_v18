from odoo import models


class PosSession(models.Model):
    _inherit = "pos.session"

    def _load_pos_data_models(self, config_id):
        result = super()._load_pos_data_models(config_id)
        return result + ["pos.product.presentation"] if "pos.product.presentation" not in result else result

    def load_presentation_barcode_product(self, barcode):
        self.ensure_one()
        self.check_access("read")
        config = self.config_id
        presentations = self.env["pos.product.presentation"]
        domain = presentations._presentation_pos_domain(config)
        presentation = presentations.search(domain + [("barcode", "=", barcode)], limit=1)
        product = presentation.product_id.with_context(display_default_code=False)
        return {
            "product.product": product.read(product._load_pos_data_fields(config.id), load=False),
        }
