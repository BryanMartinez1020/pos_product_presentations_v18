from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.barcode import check_barcode_encoding


SHEET_CAPACITIES = {"2x7xprice": 14, "4x7xprice": 28, "4x12": 48, "4x12xprice": 48}


class PresentationLabelPrice:
    """Provide the price and currency expected by Odoo's label templates."""

    def __init__(self, presentation):
        self.currency_id = presentation.currency_id
        self.price = presentation.discounted_final_price

    def _get_product_price(self, product, quantity, currency=None):
        return self.price


class PresentationLabelLayout(models.TransientModel):
    _name = "pos.presentation.label.layout"
    _description = "Diseño de etiquetas de presentación"

    presentation_id = fields.Many2one("pos.product.presentation", required=True, ondelete="cascade")
    quantity = fields.Integer(string="Cantidad", default=1, required=True)
    print_format = fields.Selection([
        ("dymo", "Dymo"),
        ("2x7xprice", "2 x 7 con precio"),
        ("4x7xprice", "4 x 7 con precio"),
        ("4x12", "4 x 12"),
        ("4x12xprice", "4 x 12 con precio"),
        ("zpl", "Etiquetas ZPL"),
        ("zplxprice", "Etiquetas ZPL con precio"),
        ("80x40", "Etiqueta de 80 × 40 mm"),
    ], string="Formato", default="2x7xprice", required=True)
    extra_html = fields.Html(string="Contenido adicional")

    def _validate_print_request(self):
        self.ensure_one()
        self.presentation_id.check_access("read")
        if not self.presentation_id.barcode:
            raise UserError(_("Ingrese o genere un código de barras antes de imprimir."))
        if self.quantity <= 0:
            raise UserError(_("La cantidad de etiquetas debe ser mayor que cero."))

    def action_print(self):
        self._validate_print_request()
        if self.print_format in SHEET_CAPACITIES:
            report_suffix = "_sheet"
        elif self.print_format.startswith("zpl"):
            report_suffix = "_zpl"
        else:
            report_suffix = "_dymo" if self.print_format == "dymo" else ""
        report = self.env.ref(f"pos_product_presentations_v18.action_report_presentation_barcode{report_suffix}")
        action = report.report_action(self, config=False)
        action["close_on_report_download"] = True
        return action

    def _native_label_values(self):
        self._validate_print_request()
        presentation = self.presentation_id
        product = presentation.product_id
        # Give QWeb a product record with presentation-specific label values in memory.
        # The saved product and its barcode are independent of this print operation.
        title = f"{product.display_name} · {presentation.name}"
        label_product = product.new({
            "name": title,
            "display_name": title,
            "default_code": product.default_code,
        }, origin=product)
        capacity = SHEET_CAPACITIES.get(self.print_format, 1)
        return {
            "quantity": {label_product: [(presentation.barcode, self.quantity)]},
            "page_numbers": (self.quantity + capacity - 1) // capacity,
            "pricelist": PresentationLabelPrice(presentation),
            "extra_html": self.extra_html,
        }

    def _uses_ean13(self):
        barcode = self.presentation_id.barcode
        return bool(barcode and check_barcode_encoding(barcode, "ean13"))

    def _wide_label_barcode_style(self):
        if self._uses_ean13():
            return "width: 37.3mm; height: 23mm;"
        return "width: 100%; max-width: 65mm; height: 14mm;"

    def _zpl_field(self, value):
        return "".join(f"_{byte:02X}" for byte in value.encode("utf-8"))

    def _native_zpl_values(self):
        self._validate_print_request()
        presentation = self.presentation_id
        product = presentation.product_id
        reference = product.default_code or ""
        title = f"{product.display_name} · {presentation.name}"
        # Zebra's EAN-13 command calculates the check digit from 12 digits.
        barcode = presentation.barcode[:-1] if self._uses_ean13() else presentation.barcode.replace(">", ">0")
        return {
            "quantity": {product: [{
                "quantity": self.quantity,
                "barcode": self._zpl_field(barcode),
                "display_name_markup": self._zpl_field(title),
                "default_code": (self._zpl_field(reference[:15]), self._zpl_field(reference[15:30])),
            }]},
            "price_included": self.print_format == "zplxprice",
            "pricelist": PresentationLabelPrice(presentation),
        }

    def _escape_native_zpl_fields(self, rendered):
        # The stock template emits ^FD directly. Enable Zebra's hex field encoding.
        if self._uses_ean13():
            rendered = rendered.replace("^BCN,100,Y,N,N", "^BEN,150,Y,N")
        return Markup(rendered.replace("^FH^FD", "^FD").replace("^FD", "^FH^FD"))
