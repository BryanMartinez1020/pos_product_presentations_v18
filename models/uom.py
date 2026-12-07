from odoo import api, models
from odoo.osv import expression


class Uom(models.Model):
    _inherit = "uom.uom"

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        search = super().name_search
        if operator not in ("ilike", "like", "=", "=ilike", "=like") or (
            (name or "").strip().casefold() not in ("", "l", "litro", "litros", "litro (l)")
        ):
            return search(name, args, operator, limit)

        litre_id = self.env.ref("uom.product_uom_litre").id
        domain = args or []
        litre = search(name, expression.AND([domain, [("id", "=", litre_id)]]), operator, 1)
        if not litre:
            return search(name, args, operator, limit)
        if limit == 1:
            return litre
        remaining = expression.AND([domain, [("id", "!=", litre_id)]])
        return litre + search(name, remaining, operator, limit - 1 if limit else limit)

    @api.depends("name")
    @api.depends_context("lang")
    def _compute_display_name(self):
        super()._compute_display_name()
        litre = self.env.ref("uom.product_uom_litre")
        if litre in self:
            litre.display_name = "Litro (L)"

    @api.model
    def _search_display_name(self, operator, value):
        domain = super()._search_display_name(operator, value)
        if not isinstance(value, str):
            return domain
        term = value.strip().casefold()
        matches = (
            operator in ("like", "ilike") and (term in "litro (l)" or term == "litros")
            or operator in ("=", "=like", "=ilike") and term in ("l", "litro", "litros", "litro (l)")
        )
        if matches:
            litre = self.env.ref("uom.product_uom_litre")
            return expression.OR([domain, [("id", "=", litre.id)]])
        return domain
