from . import models
from . import wizards


def uninstall_hook(env):
    # Odoo deletes unused units. Archive units that survive because they are
    # referenced from products or transactions so they leave active selectors.
    data = env["ir.model.data"].search([
        ("module", "=", "pos_product_presentations_v18"),
        ("model", "=", "uom.uom"),
    ])
    units = env["uom.uom"].browse(data.mapped("res_id")).exists()
    units.write({"active": False})
