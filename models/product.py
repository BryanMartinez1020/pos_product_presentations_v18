from odoo import api, fields, models


class ProductProduct(models.Model):
    _inherit = "product.product"

    pos_presentation_ids = fields.One2many("pos.product.presentation", "product_id", string="Presentaciones POS")

    @api.constrains("barcode")
    def _check_barcode_uniqueness(self):
        super()._check_barcode_uniqueness()
        self.env["pos.product.presentation"]._check_barcodes_not_assigned_to_presentations(
            self.filtered("barcode").mapped("barcode")
        )


class ProductPackaging(models.Model):
    _inherit = "product.packaging"

    @api.constrains("barcode")
    def _check_barcode_uniqueness(self):
        super()._check_barcode_uniqueness()
        self.env["pos.product.presentation"]._check_barcodes_not_assigned_to_presentations(
            self.filtered("barcode").mapped("barcode")
        )


class ProductTemplate(models.Model):
    _inherit = "product.template"

    uom_name = fields.Char(related=None, compute="_compute_presentation_uom_name")

    @api.depends("uom_id.name")
    @api.depends_context("lang")
    def _compute_presentation_uom_name(self):
        litre = self.env.ref("uom.product_uom_litre")
        for product in self:
            product.uom_name = "L" if product.uom_id == litre else product.uom_id.name

    # The standard Products menu opens product.template. Expose the single
    # concrete variant's presentations there so users do not need a technical
    # variant view for the common, one-variant case.
    pos_presentation_ids = fields.One2many(
        related="product_variant_id.pos_presentation_ids",
        depends=["product_variant_ids.pos_presentation_ids"],
        readonly=False,
        string="Presentaciones POS",
    )
