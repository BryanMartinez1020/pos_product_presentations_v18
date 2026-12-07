/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { Orderline } from "@point_of_sale/app/generic_components/orderline/orderline";
import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";
import { _t } from "@web/core/l10n/translation";

patch(Orderline.props.line.shape, {
    presentationDescription: { type: String, optional: true },
});

patch(PosOrderline.prototype, {
    _clearPresentation() {
        this.update({
            presentation_id: false,
            presentation_name: "",
            presentation_qty: 0,
            presentation_extra_qty: 0,
            presentation_factor: 0,
            presentation_price: 0,
        });
    },

    // A native quantity/price edit invalidates the commercial snapshot.
    // Overrides are deliberately kept small to avoid tampering with inventory.
    set_quantity(quantity, keep_price) {
        const result = super.set_quantity(quantity, keep_price);
        const expectedQuantity = this.presentation_qty * this.presentation_factor + (this.presentation_extra_qty || 0);
        if (this.presentation_id && Math.abs(this.qty - expectedQuantity) > 1e-8) {
            this._clearPresentation();
        }
        return result;
    },

    set_unit_price(price) {
        if (this.presentation_id && price === this.price_unit) {
            return;
        }
        if (this.presentation_id) {
            this._clearPresentation();
        }
        return super.set_unit_price(price);
    },

    get_unit_price() {
        if (this.presentation_id) {
            // Keep the package price precise when divided across its units.
            return this.price_unit;
        }
        return super.get_unit_price();
    },

    getDisplayData() {
        const data = super.getDisplayData(...arguments);
        if (this.presentation_name && this.presentation_qty && this.presentation_factor) {
            const packageCount = Math.abs(this.presentation_qty);
            const extraUnits = Math.abs(this.presentation_extra_qty || 0);
            data.presentationDescription = extraUnits
                ? _t("%s × %s + %s unidades extra, todas a %s c/u",
                    packageCount,
                    this.presentation_name,
                    extraUnits,
                    data.unitPrice
                )
                : _t("%s × %s (%s unidades c/u)",
                    packageCount,
                    this.presentation_name,
                    this.presentation_factor
                );
        }
        return data;
    },
});
